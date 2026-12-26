"""Crash recovery and startup reconciliation (v4.1 §4.4 / §12.8).

Safety-first approach: a checkpoint plus venue balance/open-order/stop reads are
reconciled before any resume. Any unresolved order, mismatch or unverifiable
balance keeps the engine halted. Operator resume is explicit; no automatic
re-entry. Checkpoint files are saved by ExecutionEngine after every audit row.
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .audit import AuditLog, canonical_json, load_checkpoint
from .config import CalibrationParams, RiskConfig
from .engine import ExecutionEngine
from .models import Order, OrderState, OrderType, Position, Side
from .state import RiskState
from .venue import Venue


class RecoveryError(RuntimeError):
    pass


@dataclass
class RecoveryReport:
    ok: bool
    resumed: bool
    issues: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    checkpoint_run_id: Optional[str] = None
    new_run_id: Optional[str] = None
    positions_reconstructed: int = 0
    open_orders_reconciled: int = 0
    stops_repaired: int = 0
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok, "resumed": self.resumed, "issues": self.issues,
            "warnings": self.warnings, "checkpoint_run_id": self.checkpoint_run_id,
            "new_run_id": self.new_run_id, "positions_reconstructed": self.positions_reconstructed,
            "open_orders_reconciled": self.open_orders_reconciled,
            "stops_repaired": self.stops_repaired, "summary": self.summary,
        }


def _calib_hash(calib: CalibrationParams) -> str:
    return hashlib.sha256(canonical_json(calib.to_dict()).encode("utf-8")).hexdigest()


def _order_from_dict(d: dict[str, Any]) -> Order:
    return Order(
        client_id=d["client_id"], pair=d["pair"], side=Side(d["side"]), qty=float(d["qty"]),
        order_type=OrderType(d["order_type"]), price=d.get("price"), stop_price=d.get("stop_price"),
        limit_price=d.get("limit_price"), post_only=bool(d.get("post_only", False)),
        role=d.get("role", "entry"), state=OrderState(d["state"]), order_id=d.get("order_id"),
        filled_qty=float(d.get("filled_qty", 0.0)), avg_fill_price=d.get("avg_fill_price"),
        t_send=d.get("t_send"), t_ack=d.get("t_ack"), t_fill=d.get("t_fill"),
        created_ts=float(d.get("created_ts", 0.0)), slice_index=int(d.get("slice_index", 0)),
        intent_seq=int(d.get("intent_seq", 0)), reduce_only=bool(d.get("reduce_only", False)),
    )


def _position_from_dict(d: dict[str, Any]) -> Position:
    return Position(
        pair=d["pair"], qty=float(d["qty"]), avg_entry=float(d["avg_entry"]),
        stop_price=d.get("stop_price"), stop_order_id=d.get("stop_order_id"),
        stop_client_id=d.get("stop_client_id"), stop_qty=float(d.get("stop_qty", 0.0)),
        stop_filled_qty=float(d.get("stop_filled_qty", 0.0)),
        stop_state=d.get("stop_state", "NONE"), stop_triggered_ts=d.get("stop_triggered_ts"),
        planned_qty=float(d.get("planned_qty", 0.0)), intent_seq=int(d.get("intent_seq", 0)),
        opened_ts=float(d.get("opened_ts", 0.0)), exit_confirmed=bool(d.get("exit_confirmed", False)),
        exit_avg_price=d.get("exit_avg_price"), exit_ts=d.get("exit_ts"),
        entry_equity=float(d.get("entry_equity", 0.0)), risk_amount=float(d.get("risk_amount", 0.0)),
    )


def _restore_state(state: RiskState, cp_state: dict[str, Any]) -> None:
    state.equity = float(cp_state.get("equity", 0.0))
    state.day_start_equity = float(cp_state.get("day_start_equity", 0.0))
    state.day_peak = float(cp_state.get("day_peak", 0.0))
    state.realized_pnl_today = float(cp_state.get("realized_pnl_today", 0.0))
    state.positions = {k: _position_from_dict(v) for k, v in cp_state.get("positions", {}).items()}
    state.working_entries = {k: _order_from_dict(v) for k, v in cp_state.get("working_entries", {}).items()}
    state.pending_entries = {k: _order_from_dict(v) for k, v in cp_state.get("pending_entries", {}).items()}
    state.regimes = dict(cp_state.get("regimes", {}))
    state.planned_stops = {k: float(v) for k, v in cp_state.get("planned_stops", {}).items()}
    state.data_quality = {k: bool(v) for k, v in cp_state.get("data_quality", {}).items()}
    state.marks = {k: float(v) for k, v in cp_state.get("marks", {}).items()}
    state.listing_ages = {k: int(v) for k, v in cp_state.get("listing_ages", {}).items()}
    state.spot_pairs = set(cp_state.get("spot_pairs", []))
    state.bucket_map = dict(cp_state.get("bucket_map", {}))
    state.halted = True  # recovery always starts halted; resume is explicit
    state.in_window = bool(cp_state.get("in_window", True))
    state.api_unhealthy = bool(cp_state.get("api_unhealthy", False))
    state.has_derivative_position = bool(cp_state.get("has_derivative_position", False))
    state.loss_streak = int(cp_state.get("loss_streak", 0))
    m = cp_state.get("minutes_since_last_loss")
    state.minutes_since_last_loss = float("inf") if m is None else float(m)
    state.entries_last_hour = int(cp_state.get("entries_last_hour", 0))


def _venue_balances(venue: Venue, cfg: RiskConfig) -> tuple[Optional[dict[str, float]], Optional[str]]:
    """Return pair -> held base quantity, or None plus reason if unavailable."""
    held = getattr(venue, "held", None)
    if isinstance(held, dict):
        return {p: float(held.get(p, 0.0)) for p in cfg.universe}, None
    if getattr(venue, "live", False) and hasattr(venue, "account_balances"):
        try:
            bals = venue.account_balances()
        except Exception as e:  # noqa: BLE001
            return None, f"account balances unavailable: {type(e).__name__}: {e}"
        out = {}
        for pair in cfg.universe:
            base = pair.split("-")[0]
            out[pair] = float(bals.get(base, 0.0))
        return out, None
    return None, "venue exposes no balance source for reconciliation"


def recover_engine(cfg: RiskConfig, calib: CalibrationParams, audit: AuditLog, venue: Venue,
                   checkpoint_path: str | Path, *, operator_resume: bool = False,
                   checkpoint_out: Optional[str | Path] = None,
                   state: Optional[RiskState] = None) -> tuple[ExecutionEngine, RecoveryReport]:
    """Reconcile a previous checkpoint with the venue and construct a new engine.

    The returned engine is halted unless every check passes AND operator_resume is
    true. A new run_id is always created; the old audit hash chain continues.
    """
    state = state or RiskState.from_config(cfg)
    engine = ExecutionEngine(cfg, calib, state, audit, venue,
                             checkpoint_path=str(checkpoint_out) if checkpoint_out else None)
    report = RecoveryReport(ok=False, resumed=False, new_run_id=engine.run_id, summary="not evaluated")
    p = Path(checkpoint_path)
    ok_audit, audit_errs = audit.verify()
    if not ok_audit:
        raise RecoveryError("audit chain invalid: " + "; ".join(audit_errs[:3]))
    if not p.exists():
        report.issues.append(f"checkpoint not found: {p}")
        report.summary = "no checkpoint; refusing automatic recovery"
        state.halted = True
        engine._append("recovery", result="blocked", reason=report.summary, issues=report.issues)
        return engine, report
    try:
        cp = load_checkpoint(p)
    except Exception as e:  # noqa: BLE001
        report.issues.append(f"checkpoint unreadable: {type(e).__name__}: {e}")
        report.summary = "checkpoint unreadable"
        state.halted = True
        engine._append("recovery", result="blocked", reason=report.summary, issues=report.issues)
        return engine, report
    if not isinstance(cp, dict) or cp.get("schema") != "ta1-checkpoint-v1":
        report.issues.append("checkpoint schema unsupported")
        report.summary = "schema mismatch"
        state.halted = True
        engine._append("recovery", result="blocked", reason=report.summary, issues=report.issues)
        return engine, report
    report.checkpoint_run_id = cp.get("run_id")
    if cp.get("config_hash") != cfg.config_hash:
        report.issues.append("config hash differs from checkpoint")
    if cp.get("calib_hash") != _calib_hash(calib):
        report.issues.append("calibration params differ from checkpoint")
    rows = audit.records()
    row_hashes = {r.get("hash") for r in rows}
    if cp.get("audit_head") not in row_hashes:
        report.issues.append("checkpoint audit_head not present in audit file")
    elif rows and rows[-1].get("hash") != cp.get("audit_head"):
        report.issues.append("checkpoint is stale: audit has rows after checkpoint")
    # Restore state regardless, so the operator can inspect it in the halted engine.
    _restore_state(state, cp.get("state", {}))
    engine.closed_positions = [_position_from_dict(x) for x in cp.get("closed_positions", [])]
    engine.intent_seq = int(cp.get("intent_seq", 0))
    engine._aux_index = int(cp.get("aux_index", 900))
    engine.consecutive_errors = int(cp.get("consecutive_errors", 0))
    state.halted = True
    report.positions_reconstructed = len(state.positions)

    # --- working entry orders: must still exist and be non-terminal at venue ---
    open_views = []
    try:
        open_views = venue.open_orders()
    except Exception as e:  # noqa: BLE001
        report.issues.append(f"open orders unavailable: {type(e).__name__}: {e}")
    open_by_cid = {v.client_id: v for v in open_views}
    for cid, o in list(state.working_entries.items()):
        v = open_by_cid.get(cid)
        if v is None:
            try:
                v = venue.get_order(cid)
            except Exception:  # noqa: BLE001
                v = None
        if v is None:
            report.issues.append(f"working entry {cid} not found at venue; unresolved")
        elif v.state in (OrderState.FILLED, OrderState.CANCELLED, OrderState.REJECTED):
            report.issues.append(f"working entry {cid} is terminal at venue ({v.state.value}); needs fill/close reconciliation")
        else:
            report.open_orders_reconciled += 1

    # --- pending (unknown) entry orders: must resolve, never be ignored ---
    for cid, o in list(state.pending_entries.items()):
        try:
            v = venue.get_order(cid)
        except Exception:  # noqa: BLE001
            v = None
        if v is None:
            report.issues.append(f"pending UNKNOWN entry {cid} cannot be resolved at venue")
        elif v.state in (OrderState.CANCELLED, OrderState.REJECTED):
            o.state = v.state
            state.pending_entries.pop(cid, None)
            report.warnings.append(f"pending order {cid} resolved as {v.state.value} at venue")
        elif v.state == OrderState.FILLED:
            report.issues.append(f"pending order {cid} filled during crash; requires fill reconciliation (not automatic)")
        else:
            report.issues.append(f"pending order {cid} is still non-terminal ({v.state.value}); unresolved")

    # --- positions vs venue balances (pre-repair) ---
    bal, bal_err = _venue_balances(venue, cfg)
    if bal is None:
        report.issues.append(bal_err or "no balance source")

    def _check_balances(prefix: str) -> None:
        if bal is None:
            return
        for pair in cfg.universe:
            internal = state.positions[pair].qty if pair in state.positions else 0.0
            delta = abs(bal.get(pair, 0.0) - internal)
            if delta > 1e-8:
                report.issues.append(
                    f"{prefix} balance mismatch {pair}: venue {bal.get(pair, 0.0):.8f} vs internal {internal:.8f}")

    _check_balances("pre-repair")

    # --- stops and positions ---
    for pair in list(state.positions.keys()):
        pos = state.positions.get(pair)
        if pos is None:
            continue
        if pos.stop_client_id:
            try:
                sv = venue.get_order(pos.stop_client_id)
            except Exception:  # noqa: BLE001
                sv = None
            if sv is None:
                report.warnings.append(f"protective stop missing for {pair}; re-placing at same price {pos.stop_price}")
                pos.stop_client_id = None; pos.stop_order_id = None; pos.stop_qty = 0.0
                pos.stop_state = "NONE"
                if engine._ensure_stop(pair):
                    report.stops_repaired += 1
                else:
                    engine._emergency_close(pair, "recovery_stop_reprotect_failed")
                    report.warnings.append(f"stop re-place failed for {pair}; emergency close attempted")
                continue
            if float(sv.filled_qty or 0.0) > float(pos.stop_filled_qty or 0.0):
                engine._apply_stop_exit(pair, pos, sv)
                if pair not in state.positions:
                    continue
            raw = sv.raw or {}
            if sv.state == OrderState.FILLED:
                if pair in state.positions:
                    engine._emergency_close(pair, "recovery_stop_filled_residual")
                continue
            if sv.state in (OrderState.CANCELLED, OrderState.REJECTED):
                report.warnings.append(f"protective stop for {pair} was {sv.state.value}; re-placing at same price")
                pos.stop_client_id = None; pos.stop_order_id = None; pos.stop_qty = 0.0
                pos.stop_state = "NONE"; pos.stop_filled_qty = 0.0
                if engine._ensure_stop(pair):
                    report.stops_repaired += 1
                else:
                    engine._emergency_close(pair, "recovery_stop_cancelled")
                continue
            triggered = raw.get("trigger_status") == "STOP_TRIGGERED" or pos.stop_state == "TRIGGERED"
            if triggered:
                pos.stop_state = "TRIGGERED"
                pos.stop_triggered_ts = pos.stop_triggered_ts or engine.clock()
                engine._reconcile_position_stop(pair)  # may apply fills / timeout-escalate
                if pair in state.positions:
                    report.open_orders_reconciled += 1
            else:
                pos.stop_state = "ACTIVE"
                if pos.stop_qty < pos.qty - 1e-12:
                    if engine._ensure_stop(pair):
                        report.stops_repaired += 1
                    else:
                        engine._emergency_close(pair, "recovery_stop_resize_failed")
                else:
                    report.open_orders_reconciled += 1
        else:
            report.warnings.append(f"position {pair} has no stop id in checkpoint; attempting re-protection")
            pos.stop_state = "NONE"
            if engine._ensure_stop(pair):
                report.stops_repaired += 1
            else:
                engine._emergency_close(pair, "recovery_stop_missing")

    # --- orphan open orders after stop reconciliation ---
    try:
        open_after = venue.open_orders()
    except Exception:  # noqa: BLE001
        open_after = []
    allowed = set(state.working_entries) | {p.stop_client_id for p in state.positions.values() if p.stop_client_id}
    for v in open_after:
        if v.client_id not in allowed:
            report.issues.append(f"orphan open order at venue not in checkpoint: {v.client_id}")

    # --- re-read balances after any fills/repairs ---
    bal2, bal_err2 = _venue_balances(venue, cfg)
    if bal2 is not None:
        bal = bal2
        # remove earlier mismatch issues now that repair may have reconciled them
        report.issues = [x for x in report.issues if "balance mismatch" not in x]
        _check_balances("post-repair")
    else:
        report.issues.append(bal_err2 or "balance source unavailable after repair")

    report.ok = not report.issues
    if report.issues:
        state.halted = True
        report.resumed = False
        report.summary = "reconciliation failed; engine remains halted"
        engine._append("recovery", result="blocked", reason=report.summary,
                       issues=report.issues, warnings=report.warnings,
                       checkpoint_run_id=report.checkpoint_run_id, positions=report.positions_reconstructed)
        return engine, report

    # Every check passed. Resume only on explicit operator instruction.
    state.halted = True
    engine._append("recovery", result="pass", reason="reconciliation passed; awaiting operator resume",
                   warnings=report.warnings, checkpoint_run_id=report.checkpoint_run_id,
                   positions=report.positions_reconstructed, stops_repaired=report.stops_repaired)
    if operator_resume:
        state.halted = False
        report.resumed = True
        report.summary = "reconciliation passed; operator resume applied"
        engine._append("recovery_resumed", result="pass", reason=report.summary,
                       checkpoint_run_id=report.checkpoint_run_id)
    else:
        report.resumed = False
        report.summary = "reconciliation passed; operator resume NOT given; engine remains halted"
    engine._reconciled = True
    return engine, report
