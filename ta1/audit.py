"""Append-only, sha256 hash-chained audit log for TA-1 v4."""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional

GENESIS = "0" * 64
HASH_ALG = "sha256"


class AuditChainError(RuntimeError):
    pass


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_hash(record_without_hash: dict[str, Any], prev_hash: str) -> str:
    body = canonical_json(record_without_hash)
    return hashlib.sha256((prev_hash + body).encode("utf-8")).hexdigest()


def verify_records(records: Iterable[dict[str, Any]], anchor: str = GENESIS) -> tuple[bool, list[str]]:
    """Verify one continuous hash chain across the audit file (v4.1 F-07).

    The chain runs across run boundaries. `prev_hash` is the previous row's hash
    regardless of run_id; GENESIS is used only for the first row of a fresh file
    (or for a rotated file whose first row uses the previous file's last hash as
    an external anchor).
    """
    errors: list[str] = []
    prev = anchor
    for i, r in enumerate(records):
        run = r.get("run_id")
        if not run:
            errors.append(f"row {i}: missing run_id")
            continue
        if r.get("prev_hash") != prev:
            errors.append(f"row {i}: prev_hash mismatch (run {run})")
        body = dict(r)
        got = body.pop("hash", None)
        want = compute_hash(body, prev)
        if got != want:
            errors.append(f"row {i}: hash mismatch for run {run}")
        prev = got or ""
    return (not errors), errors


def read_records(path: str | Path) -> list[dict[str, Any]]:
    p = Path(path)
    if not p.exists():
        return []
    out = []
    with p.open("r", encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError as e:
                raise AuditChainError(f"invalid JSON at {p}:{i}: {e}") from e
    return out


class AuditLog:
    """Append-only JSONL audit log. One hash chain per run_id."""

    def __init__(self, path: str | Path, *, verify_existing: bool = True,
                 chain_anchor: str = GENESIS):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.chain_anchor = chain_anchor
        self._last_hash: str = chain_anchor
        self._last_run_hash: dict[str, str] = {}
        self._run_ids: set[str] = set()
        if self.path.exists() and self.path.stat().st_size > 0:
            existing = read_records(self.path)
            ok, errors = verify_records(existing, anchor=chain_anchor)
            if not ok and verify_existing:
                raise AuditChainError("existing audit log failed verification: " + "; ".join(errors[:5]))
            for r in existing:
                run = r.get("run_id")
                if run:
                    self._run_ids.add(run)
                    self._last_run_hash[run] = r["hash"]
            if existing:
                self._last_hash = existing[-1]["hash"]

    def run_exists(self, run_id: str) -> bool:
        return run_id in self._run_ids

    def last_hash(self, run_id: Optional[str] = None) -> str:
        if run_id is None:
            return self._last_hash
        return self._last_run_hash.get(run_id, GENESIS)

    def append(self, record: dict[str, Any]) -> dict[str, Any]:
        rec = dict(record)
        run = rec.get("run_id")
        if not run:
            raise ValueError("audit record needs run_id")
        rec.setdefault("ts", time.time())
        if "hash" in rec:
            raise ValueError("do not supply hash; AuditLog computes it")
        rec["prev_hash"] = self._last_hash
        rec["hash"] = compute_hash(rec, rec["prev_hash"])
        line = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
        with self.path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(line + "\n")
            f.flush()
            os.fsync(f.fileno())
        self._last_hash = rec["hash"]
        self._last_run_hash[run] = rec["hash"]
        self._run_ids.add(run)
        return rec

    def records(self, run_id: Optional[str] = None) -> list[dict[str, Any]]:
        rows = read_records(self.path)
        if run_id is not None:
            rows = [r for r in rows if r.get("run_id") == run_id]
        return rows

    def verify(self) -> tuple[bool, list[str]]:
        return verify_records(read_records(self.path), anchor=self.chain_anchor)


def save_checkpoint(path: str | Path, payload: dict[str, Any]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def load_checkpoint(path: str | Path) -> Optional[dict[str, Any]]:
    p = Path(path)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def filter_order_attempts(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Calibration row filter: entry intent, action == order, non-rejected outcome."""
    out = []
    for r in rows:
        intent = r.get("intent")
        if intent is None:
            intent = r.get("role")
        if r.get("action") == "order" and intent == "entry" and "outcome" in r and r.get("outcome") != "rejected":
            out.append(r)
    return out


def last_step(rows: list[dict[str, Any]], run_id: str) -> int:
    steps = [r.get("step", 0) for r in rows if r.get("run_id") == run_id]
    return int(max(steps)) if steps else 0


# ------------------------------- external audit anchor -------------------------------
ANCHOR_HASH_ALG = "sha256"


def _anchor_hash(record_without_hash: dict[str, Any], prev_anchor_hash: str) -> str:
    return hashlib.sha256(
        (prev_anchor_hash + canonical_json(record_without_hash)).encode("utf-8")
    ).hexdigest()


def read_anchor_entries(anchor_path: str | Path) -> list[dict[str, Any]]:
    p = Path(anchor_path)
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def anchor_audit(audit_path: str | Path, anchor_path: str | Path) -> dict[str, Any]:
    """Append a chained external anchor for the current audit head to `anchor_path`.

    The anchor must live outside the project directory (e.g. on the encrypted
    vault or another trusted location) to protect against suffix truncation of
    the audit file. Anchors themselves are hash-chained.
    """
    ap = Path(audit_path)
    rows = read_records(ap)
    ok, errs = verify_records(rows)
    if not ok:
        raise AuditChainError("cannot anchor an invalid audit chain: " + "; ".join(errs[:3]))
    entries = read_anchor_entries(anchor_path)
    prev = entries[-1].get("anchor_hash", GENESIS) if entries else GENESIS
    for i, e in enumerate(entries):
        p = entries[i - 1].get("anchor_hash", GENESIS) if i else GENESIS
        body = dict(e)
        got = body.pop("anchor_hash", None)
        if e.get("prev_anchor_hash") != p or got != _anchor_hash(body, p):
            raise AuditChainError(f"anchor chain invalid at entry {i}")
    rec: dict[str, Any] = {
        "ts": time.time(),
        "audit_file": str(ap.resolve()),
        "rows": len(rows),
        "head_hash": rows[-1]["hash"] if rows else GENESIS,
        "last_ts": rows[-1].get("ts") if rows else None,
        "prev_anchor_hash": prev,
        "hash_alg": HASH_ALG,
    }
    rec["anchor_hash"] = _anchor_hash(rec, prev)
    apath = Path(anchor_path)
    apath.parent.mkdir(parents=True, exist_ok=True)
    with apath.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())
    return rec


def verify_anchor(audit_path: str | Path, anchor_path: str | Path) -> dict[str, Any]:
    """Verify audit chain and compare it with every anchor for this audit file.

    Detects suffix truncation (current rows < anchored rows) and prefix edits
    (anchored head row's hash no longer present at the same index). Appending new
    rows after an anchor is allowed; those rows are chain-verified.
    """
    ap = Path(audit_path); resolved = str(ap.resolve())
    rows = read_records(ap) if ap.exists() else []
    ok, errors = verify_records(rows)
    entries = read_anchor_entries(anchor_path)
    if not entries:
        return {"ok": False, "reason": "no anchor entries", "errors": ["anchor file missing or empty"],
                "current_rows": len(rows), "anchored_rows": None}
    # Verify anchor chain itself.
    prev = GENESIS
    for i, e in enumerate(entries):
        body = dict(e); got = body.pop("anchor_hash", None)
        if e.get("prev_anchor_hash") != prev or got != _anchor_hash(body, prev):
            return {"ok": False, "reason": f"anchor chain corrupt at entry {i}", "errors": ["anchor hash mismatch"],
                    "current_rows": len(rows), "anchored_rows": e.get("rows")}
        prev = got or ""
    relevant = [e for e in entries if e.get("audit_file") == resolved or e.get("audit_file") == str(audit_path)]
    if not relevant:
        return {"ok": False, "reason": "no anchor for this audit file", "errors": [],
                "current_rows": len(rows), "anchored_rows": None}
    latest = relevant[-1]
    arows = int(latest.get("rows", 0))
    if not ok:
        return {"ok": False, "reason": "audit chain invalid", "errors": errors[:10],
                "current_rows": len(rows), "anchored_rows": arows}
    if len(rows) < arows:
        return {"ok": False, "reason": "audit tail truncated: current rows below anchored count",
                "errors": [], "current_rows": len(rows), "anchored_rows": arows,
                "anchored_head": latest.get("head_hash"), "current_head": rows[-1]["hash"] if rows else None}
    if arows > 0 and rows[arows - 1].get("hash") != latest.get("head_hash"):
        return {"ok": False, "reason": "anchored row hash changed (audit history rewritten)",
                "errors": [], "current_rows": len(rows), "anchored_rows": arows,
                "anchored_head": latest.get("head_hash"), "current_head": rows[arows - 1].get("hash")}
    if arows == 0 and len(rows) > 0:
        # The anchor was taken on an empty file; any later rows are valid new data.
        pass
    return {"ok": True, "reason": "audit chain and external anchor agree",
            "errors": [], "current_rows": len(rows), "anchored_rows": arows,
            "anchored_head": latest.get("head_hash"), "current_head": rows[-1]["hash"] if rows else GENESIS,
            "new_rows_since_anchor": len(rows) - arows, "anchor_ts": latest.get("ts")}
