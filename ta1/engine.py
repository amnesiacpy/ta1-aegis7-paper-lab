"""Execution engine: router, slicer, order state machine, stops and reconciliation.

Default venue is SimVenue for stage-1 tests. A live venue must call
deployment.require_live_allowed(cfg) itself; this engine additionally refuses a
live venue unless config.deployment_stage is a live stage.
"""
from __future__ import annotations

import math
import secrets
import time
import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from .audit import AuditLog, canonical_json, save_checkpoint
from .buckets import base_key
from .calibration import bootstrap_params
from .config import CalibrationParams, RiskConfig
from .deployment import DeploymentError, live_trading_allowed
from .gates import GateResult, gates
from .models import Order, OrderState, OrderType, Position, Side
from .operator import OperatorNotifier
from .state import RiskState
from .venue import SimVenue, Venue, VenueOrderView


class RunIdCollision(RuntimeError):
    pass


@dataclass
class EntryResult:
    status: str  # filled | partial | cancelled | rejected | blocked | skipped | unknown | halted
    qty: float = 0.0
    filled_qty: float = 0.0
    avg_fill_price: Optional[float] = None
    order_ids: list[str] = field(default_factory=list)
    client_ids: list[str] = field(default_factory=list)
    gate: Optional[str] = None
    reason: str = ""
    residual_qty: float = 0.0


class ExecutionEngine:
    def __init__(self, cfg: RiskConfig, calib: CalibrationParams, state: RiskState,
                 audit: AuditLog, venue: Venue, *, notifier: Optional[OperatorNotifier] = None,
                 run_id: Optional[str] = None, clock=time.time, sleep=time.sleep,
                 step: int = 0, checkpoint_path: Optional[str] = None):
        self.cfg = cfg
        self.calib = calib
        self.state = state
        self.audit = audit
        self.venue = venue
        self.clock = clock
        self._sleep = sleep
        self.notifier = notifier or OperatorNotifier(cfg)
        self.step = step
        self.checkpoint_path = checkpoint_path
        if getattr(venue, "live", False) and not live_trading_allowed(cfg):
            raise DeploymentError(f"live venue refused at deployment_stage={cfg.deployment_stage!r}")
        if run_id is None:
            run_id = f"{datetime.now(timezone.utc).strftime('%Y-%m-%d')}-{secrets.token_hex(4)}"
        if audit.run_exists(run_id):
            raise RunIdCollision(f"run_id {run_id!r} already exists in audit log; aborting")
        self.run_id = run_id
        self.intent_seq = 0
        self._aux_index = 900
        self.closed_positions: list[Position] = []
        self.cancelled_makers: list[dict[str, Any]] = []
        self.consecutive_errors = 0
        self._reconciled = False  # only a completed, verified reconciliation may set this true
        self._reconcile_delta_usd = 0.0

    # ------------------------------------------------------------------ ids
    def _client_id(self, pair: str, side: Side, intent_seq: int, slice_index: int) -> str:
        return f"{self.run_id}-{pair}-{side.value}-{intent_seq}-{slice_index}"

    def _next_intent_seq(self) -> int:
        self.intent_seq += 1
        return self.intent_seq

    def _next_aux_index(self) -> int:
        self._aux_index += 1
        return self._aux_index

    # ------------------------------------------------------------------ records
    def _record(self, action: str, **kw) -> dict[str, Any]:
        rec: dict[str, Any] = {
            "ts": self.clock(), "run_id": self.run_id, "step": self.step, "actor": "TA-1",
            "action": action,
            "pair": kw.get("pair"), "side": kw.get("side"),
            "qty": kw.get("qty"), "price": kw.get("price"), "stop": kw.get("stop"),
            "risk_amount": kw.get("risk_amount"), "client_id": kw.get("client_id"),
            "gate": kw.get("gate"), "result": kw.get("result"),
            "t_send": kw.get("t_send"), "t_ack": kw.get("t_ack"), "t_fill": kw.get("t_fill"),
            "round_trip_ms": kw.get("round_trip_ms"), "fill_latency_ms": kw.get("fill_latency_ms"),
            "spread_bps": kw.get("spread_bps"), "regime_at_submit": kw.get("regime_at_submit"),
            "depth_at_touch_usd": kw.get("depth_at_touch_usd"), "timeout_sec": kw.get("timeout_sec"),
            "markout_5s_bps": kw.get("markout_5s_bps"), "markout_30s_bps": kw.get("markout_30s_bps"),
            "near_miss": kw.get("near_miss"), "near_miss_drift_bps": kw.get("near_miss_drift_bps"),
            "time_to_near_miss_sec": kw.get("time_to_near_miss_sec"),
            "near_miss_event_ts": kw.get("near_miss_event_ts"),
            "stop_state": kw.get("stop_state"), "exit_confirmed": kw.get("exit_confirmed"),
            "equity_before": kw.get("equity_before"), "equity_after": kw.get("equity_after"),
            "reason": kw.get("reason"), "intent_seq": kw.get("intent_seq"),
            "slice_index": kw.get("slice_index"), "order_type": kw.get("order_type"),
            "role": kw.get("role"), "filled_qty": kw.get("filled_qty"),
            "intent": kw.get("intent", kw.get("role")),
            "avg_fill_price": kw.get("avg_fill_price"),
            "fill_fraction": kw.get("fill_fraction"),
            "t_fill_sec": kw.get("t_fill_sec"),
        }
        # outcome is present ONLY on maker-entry attempt rows. Calibration filters
        # on the presence of this key, so unknown/stop/exit records omit it.
        if kw.get("outcome") is not None:
            rec["outcome"] = kw["outcome"]
        for k, v in kw.items():
            if k not in rec and v is not None:
                rec[k] = v
        if rec["intent"] is None and action in ("gate_check", "skip"):
            rec["intent"] = "entry"  # proposal-level records concern entry intent
        if rec["equity_before"] is None:
            rec["equity_before"] = self.state.equity
        if rec["equity_after"] is None:
            rec["equity_after"] = self.state.equity
        return self.audit.append(rec)

    def _append(self, action: str, **kw):
        rec = self._record(action, **kw)
        if self.checkpoint_path:
            try:
                save_checkpoint(self.checkpoint_path, self.export_checkpoint(audit_head=rec["hash"]))
            except Exception:
                pass
        return rec

    # ------------------------------------------------------------------ checkpointing
    @staticmethod
    def _order_dict(o: Order) -> dict[str, Any]:
        return {
            "client_id": o.client_id, "pair": o.pair, "side": o.side.value, "qty": o.qty,
            "order_type": o.order_type.value, "price": o.price, "stop_price": o.stop_price,
            "limit_price": o.limit_price, "post_only": o.post_only, "role": o.role,
            "state": o.state.value, "order_id": o.order_id, "filled_qty": o.filled_qty,
            "avg_fill_price": o.avg_fill_price, "t_send": o.t_send, "t_ack": o.t_ack,
            "t_fill": o.t_fill, "created_ts": o.created_ts, "slice_index": o.slice_index,
            "intent_seq": o.intent_seq, "reduce_only": o.reduce_only,
        }

    @staticmethod
    def _position_dict(p: Position) -> dict[str, Any]:
        return {
            "pair": p.pair, "qty": p.qty, "avg_entry": p.avg_entry, "stop_price": p.stop_price,
            "stop_order_id": p.stop_order_id, "stop_client_id": p.stop_client_id,
            "stop_qty": p.stop_qty, "stop_filled_qty": p.stop_filled_qty,
            "stop_state": p.stop_state, "stop_triggered_ts": p.stop_triggered_ts,
            "planned_qty": p.planned_qty, "intent_seq": p.intent_seq, "opened_ts": p.opened_ts,
            "exit_confirmed": p.exit_confirmed, "exit_avg_price": p.exit_avg_price,
            "exit_ts": p.exit_ts, "entry_equity": p.entry_equity, "risk_amount": p.risk_amount,
        }

    def export_checkpoint(self, audit_head: Optional[str] = None) -> dict[str, Any]:
        """Serialize the full engine state for crash recovery (v4.1 §4.4 / §12.8)."""
        st = self.state
        calib_hash = hashlib.sha256(canonical_json(self.calib.to_dict()).encode("utf-8")).hexdigest()
        return {
            "schema": "ta1-checkpoint-v1", "created_ts": self.clock(),
            "run_id": self.run_id, "step": self.step, "intent_seq": self.intent_seq,
            "aux_index": self._aux_index, "consecutive_errors": self.consecutive_errors,
            "config_hash": self.cfg.config_hash,
            "calib_hash": calib_hash, "calib_batch": self.calib.batch,
            "calib_generated_utc": self.calib.generated_utc,
            "audit_head": audit_head or self.audit.last_hash(),
            "state": {
                "equity": st.equity, "day_start_equity": st.day_start_equity, "day_peak": st.day_peak,
                "realized_pnl_today": st.realized_pnl_today,
                "positions": {k: self._position_dict(v) for k, v in st.positions.items()},
                "working_entries": {k: self._order_dict(v) for k, v in st.working_entries.items()},
                "pending_entries": {k: self._order_dict(v) for k, v in st.pending_entries.items()},
                "regimes": dict(st.regimes), "planned_stops": dict(st.planned_stops),
                "data_quality": dict(st.data_quality), "marks": dict(st.marks),
                "listing_ages": dict(st.listing_ages), "spot_pairs": sorted(st.spot_pairs),
                "bucket_map": dict(st.bucket_map), "halted": st.halted, "in_window": st.in_window,
                "api_unhealthy": st.api_unhealthy,
                "has_derivative_position": st.has_derivative_position,
                "loss_streak": st.loss_streak,
                "minutes_since_last_loss": (None if math.isinf(st.minutes_since_last_loss)
                                            else st.minutes_since_last_loss),
                "entries_last_hour": st.entries_last_hour,
            },
            "closed_positions": [self._position_dict(p) for p in self.closed_positions],
        }

    # ------------------------------------------------------------------ gates
    def _gate_log(self, pair: str, side: Side, qty: float, price: float, stop: Optional[float],
                  book, *, client_id: Optional[str], intent_seq: int, slice_index: Optional[int] = None,
                  phase: str = "parent") -> GateResult:
        before = self.state.equity
        g = gates(pair, qty, price, stop, self.cfg, self.state, book)
        try:
            spread = book.spread_bps()
            depth = book.depth_usd(self.cfg.max_spread_bps)
        except Exception:
            spread = None
            depth = None
        self._append("gate_check", pair=pair, side=side, qty=qty, price=price, stop=stop,
                     risk_amount=abs(price - stop) * qty if stop is not None else None,
                     client_id=client_id, gate=g.gate, result="pass" if g.ok else "blocked",
                     reason=f"{phase}: {g.reason}", spread_bps=spread, depth_at_touch_usd=depth,
                     regime_at_submit=self.state.regime_at_submit(pair), equity_before=before,
                     equity_after=self.state.equity, intent_seq=intent_seq, slice_index=slice_index)
        return g

    def _has_unresolved(self, pair: str, side: Side) -> bool:
        # Fail-closed: any open entry order for this pair/side blocks a second one,
        # not only rows already labelled UNKNOWN. This covers post-ack unresolved
        # states and a failed cancellation while an order is still working at venue.
        for o in self.state.all_open_orders():
            if o.pair == pair and o.side == side and not o.is_terminal:
                return True
        return False

    def note_api_error(self, kind: str, reason: str) -> int:
        """F-22/F-40: count consecutive order/market/reconcile errors; 3 => flatten."""
        self.consecutive_errors += 1
        self._append("anomaly", result="blocked", reason=f"API error ({kind}): {reason}")
        if self.consecutive_errors >= 3:
            self.flatten_all(f"3 consecutive API errors ({kind})")
        return self.consecutive_errors

    def note_api_success(self) -> None:
        self.consecutive_errors = 0

    # ------------------------------------------------------------------ router / entry
    def submit_entry(self, pair: str, side: Side | str, qty: float, target_price: float, stop: float, *,
                     regime: Optional[str] = None, intent_seq: Optional[int] = None) -> EntryResult:
        side = Side(side)
        if self.state.halted:
            return EntryResult("blocked", qty=qty, gate="G9", reason="halted")
        if self._has_unresolved(pair, side):
            self._append("gate_check", pair=pair, side=side, qty=qty, price=target_price, stop=stop,
                         gate="ENGINE", result="blocked", reason="unresolved mutation blocks new order",
                         intent_seq=intent_seq)
            return EntryResult("blocked", qty=qty, gate="ENGINE", reason="unresolved mutation")
        if pair in self.state.positions:
            self._append("gate_check", pair=pair, side=side, qty=qty, price=target_price, stop=stop,
                         gate="G6", result="blocked", reason="position already open for pair (conservative v4)",
                         intent_seq=intent_seq)
            return EntryResult("blocked", qty=qty, gate="G6", reason="position already open for pair")
        if qty <= 0 or target_price <= 0 or stop <= 0:
            return EntryResult("blocked", qty=qty, gate="G2", reason="non-positive qty/target/stop")

        regime = regime or self.state.regime_at_submit(pair)
        if regime is None:
            self._append("anomaly", pair=pair, side=side, qty=qty, price=target_price, stop=stop,
                         result="blocked", reason="regime unavailable; refusing proposal")
            return EntryResult("blocked", qty=qty, gate="DQ", reason="regime unavailable")
        self.state.regimes[pair] = regime
        self.state.planned_stops[pair] = float(stop)
        try:
            book = self.venue.book(pair)
            mark = book.mid()
        except Exception as e:
            self._append("anomaly", pair=pair, side=side, qty=qty, price=target_price, stop=stop,
                         result="blocked", reason=f"book unavailable: {type(e).__name__}: {e}")
            return EntryResult("blocked", qty=qty, gate="G7", reason="book unavailable")
        self.state.mark(pair, mark)
        if intent_seq is None:
            intent_seq = self._next_intent_seq()

        # Router step 2a: no-trade bucket before preview and before slicing.
        regime_now = self.state.regime_at_submit(pair)
        spread = book.spread_bps()
        if self.calib.is_no_trade(pair, regime_now, spread, self.cfg):
            self._append("skip", pair=pair, side=side, qty=qty, price=target_price, stop=stop,
                         result="blocked", reason="no_trade_bucket", spread_bps=spread,
                         regime_at_submit=regime_now, intent_seq=intent_seq,
                         depth_at_touch_usd=book.depth_usd(self.cfg.max_spread_bps))
            return EntryResult("skipped", qty=qty, gate=None, reason="no_trade_bucket")

        try:
            pv = self.venue.preview(pair, side, qty, target_price)
        except Exception as e:
            self.note_api_error("preview", f"{type(e).__name__}: {e}")
            self._append("anomaly", pair=pair, side=side, qty=qty, price=target_price, stop=stop,
                         result="blocked", reason=f"preview failed: {type(e).__name__}: {e}")
            return EntryResult("blocked", qty=qty, gate=None, reason="preview failed")
        if pv.est_slippage_bps > self.cfg.max_slippage_bps:
            self._append("skip", pair=pair, side=side, qty=qty, price=target_price, stop=stop,
                         result="blocked", reason=f"preview_slippage {pv.est_slippage_bps:.2f} > {self.cfg.max_slippage_bps}",
                         spread_bps=spread, regime_at_submit=regime_now, intent_seq=intent_seq)
            return EntryResult("skipped", qty=qty, reason="preview_slippage")

        # Parent gate check (aggregate risk + caps). Children get their own gates.
        g = self._gate_log(pair, side, qty, target_price, stop, book, client_id=None,
                           intent_seq=intent_seq, phase="parent")
        if not g.ok:
            return EntryResult("blocked", qty=qty, gate=g.gate, reason=g.reason)
        self.state.entries_last_hour += 1

        # Slicer threshold or a single child; the same child routine is used.
        if qty * target_price > self.cfg.slicer_threshold_usd and self.cfg.slice_count > 1:
            n = int(self.cfg.slice_count)
            chunks = [qty / n] * n
            # Avoid a tiny rounding residual being dropped.
            chunks[-1] = qty - sum(chunks[:-1])
        else:
            chunks = [qty]
        return self._run_chunks(pair, side, chunks, target_price, stop, intent_seq, total_qty=qty)

    def _join_price(self, pair: str, side: Side, book, target_price: float) -> float:
        tick = float(self.venue.tick_size(pair) or 0.01)
        if tick <= 0:
            tick = 0.01
        offset_bps = float(self.calib.join_offset(pair) or 0.0)
        if offset_bps > 0:
            # P2a: join further from the touch (never inside the spread when widened).
            if side == Side.BUY:
                px = min(book.best_bid * (1.0 - offset_bps / 10000.0), target_price)
            else:
                px = max(book.best_ask * (1.0 + offset_bps / 10000.0), target_price)
        elif side == Side.BUY:
            px = min(book.best_bid + tick, target_price)
        else:
            px = max(book.best_ask - tick, target_price)
        return round(px, 10)

    def _run_chunks(self, pair: str, side: Side, chunks: list[float], target_price: float, stop: float,
                    intent_seq: int, *, total_qty: float) -> EntryResult:
        filled_total = 0.0
        avg_prices: list[tuple[float, float]] = []
        order_ids: list[str] = []
        client_ids: list[str] = []
        status = "cancelled"
        i = 0
        chunks = list(chunks)
        while i < len(chunks):
            if self.state.halted:
                self._cancel_open_entries(pair)
                status = "halted"
                break
            qty = chunks[i]
            r = self._execute_post_only(pair, side, qty, target_price, stop, intent_seq,
                                        slice_index=i, planned_total_qty=total_qty, target_index=i)
            order_ids += r.order_ids
            client_ids += r.client_ids
            filled_total += r.filled_qty
            if r.avg_fill_price is not None and r.filled_qty > 0:
                avg_prices.append((r.avg_fill_price, r.filled_qty))
            if r.status in ("blocked", "rejected", "unknown", "skipped"):
                status = r.status
                # An unknown submission is an unresolved mutation: leave it in
                # pending_entries (it blocks new orders) and do not cancel it.
                if r.status != "unknown":
                    # F-02/F-28: failure mid-parent cancels remaining children and flattens any fill.
                    if self.state.positions.get(pair):
                        self._emergency_close(pair, f"slicer_child_{r.status}: {r.gate or ''} {r.reason}".strip())
                    self._cancel_open_entries(pair)
                break
            if r.status == "partial" and r.residual_qty > 1e-12:
                # remainder as a fresh child; appended now, carries the next slice index.
                chunks.append(r.residual_qty)
            if r.status in ("filled", "partial", "cancelled"):
                status = r.status if not (r.status == "filled" and i == 0) else "filled"
            # sleep between children only when another child remains.
            if i + 1 < len(chunks):
                self._sleep(self.cfg.slice_interval_sec)
                if self.state.halted:
                    continue
            i += 1
        avg = (sum(p * q for p, q in avg_prices) / sum(q for _, q in avg_prices)) if avg_prices else None
        if filled_total <= 0:
            if status not in ("halted", "unknown", "blocked", "skipped", "rejected"):
                status = "cancelled"
        elif filled_total >= total_qty - 1e-12:
            status = "filled"
        elif status not in ("halted", "blocked", "unknown"):
            status = "partial"
        return EntryResult(status=status, qty=total_qty, filled_qty=filled_total, avg_fill_price=avg,
                           order_ids=order_ids, client_ids=client_ids, residual_qty=max(0.0, total_qty - filled_total))

    def _ioc_fallback(self, pair: str, side: Side, qty: float, target_price: float, stop: float,
                      intent_seq: int, planned_total_qty: float) -> EntryResult:
        """§4.2/F-20: after a no-fill maker timeout, try IOC at the touch only if preview allows.

        This is not a maker attempt: its order row has no `outcome`, so it is excluded
        from fill-rate calibration. Preview slippage and all gates at the touch must pass.
        """
        if self.state.halted:
            return EntryResult("halted", qty=qty, reason="halted")
        book = self.venue.book(pair)
        try:
            mark = book.mid()
            self.state.mark(pair, mark)
            spread = book.spread_bps()
            depth = book.depth_usd(self.cfg.max_spread_bps)
        except Exception as e:
            self._append("anomaly", pair=pair, side=side, qty=qty, price=target_price, stop=stop,
                         result="blocked", reason=f"ioc fallback: bad book: {e}", intent_seq=intent_seq)
            return EntryResult("blocked", qty=qty, gate="G7", reason="bad book")
        regime = self.state.regime_at_submit(pair)
        if regime is None:
            return EntryResult("blocked", qty=qty, gate="DQ", reason="regime unavailable")
        if self.calib.is_no_trade(pair, regime, spread, self.cfg):
            self._append("skip", pair=pair, side=side, qty=qty, price=target_price, stop=stop,
                         result="blocked", reason="no_trade_bucket", spread_bps=spread,
                         regime_at_submit=regime, intent_seq=intent_seq, slice_index=None)
            return EntryResult("skipped", qty=qty, reason="no_trade_bucket")
        touch = book.best_ask if side == Side.BUY else book.best_bid
        if touch is None or touch <= 0:
            return EntryResult("blocked", qty=qty, gate="G7", reason="bad touch")
        try:
            pv = self.venue.preview(pair, side, qty, touch)
        except Exception as e:
            self.note_api_error("preview-ioc", f"{type(e).__name__}: {e}")
            return EntryResult("blocked", qty=qty, reason="ioc preview failed")
        if pv.est_slippage_bps > self.cfg.max_slippage_bps:
            self._append("skip", pair=pair, side=side, qty=qty, price=touch, stop=stop,
                         result="blocked",
                         reason=f"ioc_fallback_preview_slippage {pv.est_slippage_bps:.2f} > {self.cfg.max_slippage_bps}",
                         spread_bps=spread, regime_at_submit=regime, intent_seq=intent_seq,
                         depth_at_touch_usd=depth)
            return EntryResult("skipped", qty=qty, reason="ioc_fallback_preview_slippage")
        cid = self._client_id(pair, side, intent_seq, self._next_aux_index())
        g = self._gate_log(pair, side, qty, touch, stop, book, client_id=cid, intent_seq=intent_seq,
                           phase="ioc_fallback")
        if not g.ok:
            return EntryResult("blocked", qty=qty, gate=g.gate, reason=g.reason, client_ids=[cid])
        order = Order(client_id=cid, pair=pair, side=side, qty=qty, price=touch,
                      order_type=OrderType.MARKET_IOC, post_only=False, role="entry_ioc",
                      intent_seq=intent_seq, slice_index=self._aux_index)
        order.transition(OrderState.VALIDATED)
        self.state.pending_entries[cid] = order
        t0 = self.clock()
        order.t_send = t0
        order.transition(OrderState.SUBMITTED, at=t0)
        try:
            ack = self.venue.place_market_ioc(pair, side, qty, cid, reduce_only=False)
        except Exception as e:
            order.transition(OrderState.UNKNOWN)
            self.note_api_error("order-ioc", f"{type(e).__name__}: {e}")
            self._append("order", pair=pair, side=side, qty=qty, price=touch, stop=stop,
                         client_id=cid, result="blocked", execution="ioc_fallback",
                         role="entry_ioc", intent="entry", order_type=OrderType.MARKET_IOC.value,
                         t_send=t0, reason=f"ioc fallback submit unknown: {type(e).__name__}: {e}",
                         intent_seq=intent_seq, spread_bps=spread, regime_at_submit=regime)
            return EntryResult("unknown", qty=qty, client_ids=[cid], reason="ioc fallback submit unknown")
        if ack.state in (OrderState.REJECTED, OrderState.UNKNOWN):
            if ack.state == OrderState.UNKNOWN:
                order.transition(OrderState.UNKNOWN)
                self.note_api_error("order-ioc", ack.error or "ambiguous ioc submit")
            else:
                order.transition(OrderState.REJECTED)
                self.state.pending_entries.pop(cid, None)
            self._append("order", pair=pair, side=side, qty=qty, price=touch, stop=stop,
                         client_id=cid, result="blocked" if ack.state == OrderState.UNKNOWN else "rejected",
                         execution="ioc_fallback", role="entry_ioc", intent="entry",
                         order_type=OrderType.MARKET_IOC.value, t_send=t0,
                         reason=f"ioc fallback submit rejected/unknown: {ack.error or ack.state.value}",
                         intent_seq=intent_seq, spread_bps=spread, regime_at_submit=regime)
            return EntryResult("unknown" if ack.state == OrderState.UNKNOWN else "rejected",
                               qty=qty, client_ids=[cid], reason=ack.error or "ioc submit failed")
        self.note_api_success()
        order.order_id = ack.order_id
        t_ack = self.clock()
        order.t_ack = t_ack
        self.state.pending_entries.pop(cid, None)
        self.state.working_entries[cid] = order
        order.transition(OrderState.ACKNOWLEDGED, at=t_ack)
        order.transition(OrderState.WORKING)
        view = self.venue.wait_order(cid, 5.0) or self.venue.get_order(cid)
        if view is None:
            self.state.api_unhealthy = True
            return EntryResult("unknown", qty=qty, client_ids=[cid], reason="ioc order state unavailable")
        terminal = {OrderState.FILLED, OrderState.CANCELLED, OrderState.REJECTED}
        if view.state not in terminal and view.state != OrderState.PARTIAL:
            for _ in range(3):
                self._sleep(0.05)
                try:
                    v2 = self.venue.get_order(cid)
                except Exception:
                    v2 = None
                if v2 is not None and v2.state in terminal:
                    view = v2
                    break
        if view.state not in terminal and view.state != OrderState.PARTIAL:
            self.state.api_unhealthy = True
            self._append("order", pair=pair, side=side, qty=qty, price=touch, stop=stop,
                         client_id=cid, result="blocked", execution="ioc_fallback", role="entry_ioc",
                         intent="entry", order_type=OrderType.MARKET_IOC.value, t_send=t0, t_ack=t_ack,
                         reason=f"ioc fallback unresolved: {view.state.value}", intent_seq=intent_seq,
                         spread_bps=spread, regime_at_submit=regime)
            return EntryResult("unknown", qty=qty, client_ids=[cid], reason="ioc fallback unresolved")
        filled = min(qty, max(0.0, float(view.filled_qty or 0.0)))
        avg = view.avg_fill_price if view.avg_fill_price is not None else touch
        if filled >= qty - 1e-12:
            order.transition(OrderState.FILLED, at=view.t_fill or self.clock())
            outcome = "filled"
        elif filled > 0:
            if order.state == OrderState.WORKING:
                order.transition(OrderState.PARTIAL, at=view.t_fill or self.clock())
            outcome = "partial"
        else:
            order.transition(OrderState.CANCEL_PENDING)
            order.transition(OrderState.CANCELLED)
            outcome = "cancelled"
        self.state.working_entries.pop(cid, None)
        if filled > 0:
            self._apply_entry_fill(pair, side, filled, avg, intent_seq, planned_total_qty, stop)
        self._append("order", pair=pair, side=side, qty=qty, price=touch, stop=stop,
                     client_id=cid, result="filled" if filled > 0 else "blocked",
                     execution="ioc_fallback", role="entry_ioc", intent="entry",
                     order_type=OrderType.MARKET_IOC.value, t_send=t0, t_ack=t_ack,
                     t_fill=view.t_fill, filled_qty=filled, avg_fill_price=avg if filled > 0 else None,
                     fill_fraction=round(filled / qty, 6) if qty else 0.0,
                     round_trip_ms=max(0.0, (t_ack - t0) * 1000.0),
                     spread_bps=spread, regime_at_submit=regime, depth_at_touch_usd=depth,
                     intent_seq=intent_seq, reason=f"ioc fallback after maker timeout ({outcome})",
                     stop_state=(self.state.positions[pair].stop_state if pair in self.state.positions else "NONE"),
                     exit_confirmed=False)
        return EntryResult(status=outcome, qty=qty, filled_qty=filled,
                           avg_fill_price=avg if filled > 0 else None,
                           order_ids=[ack.order_id] if ack.order_id else [], client_ids=[cid],
                           residual_qty=max(0.0, qty - filled), reason="ioc fallback")

    def _execute_post_only(self, pair: str, side: Side, qty: float, target_price: float, stop: float,
                           intent_seq: int, *, slice_index: int, planned_total_qty: float,
                           target_index: int) -> EntryResult:
        book = self.venue.book(pair)
        try:
            mark = book.mid()
            self.state.mark(pair, mark)
            spread = book.spread_bps()
            depth = book.depth_usd(self.cfg.max_spread_bps)
        except Exception as e:
            self._append("anomaly", pair=pair, side=side, qty=qty, price=target_price, stop=stop,
                         result="blocked", reason=f"bad book: {e}", intent_seq=intent_seq, slice_index=slice_index)
            return EntryResult("blocked", qty=qty, gate="G7", reason="bad book")
        regime = self.state.regime_at_submit(pair)
        if self.calib.is_no_trade(pair, regime, spread, self.cfg):
            self._append("skip", pair=pair, side=side, qty=qty, price=target_price, stop=stop,
                         result="blocked", reason="no_trade_bucket", spread_bps=spread,
                         regime_at_submit=regime, intent_seq=intent_seq, slice_index=slice_index)
            return EntryResult("skipped", qty=qty, reason="no_trade_bucket")
        price = self._join_price(pair, side, book, target_price)
        cid = self._client_id(pair, side, intent_seq, slice_index)
        g = self._gate_log(pair, side, qty, price, stop, book, client_id=cid, intent_seq=intent_seq,
                           slice_index=slice_index, phase="child")
        if not g.ok:
            return EntryResult("blocked", qty=qty, gate=g.gate, reason=g.reason, client_ids=[cid])

        order = Order(client_id=cid, pair=pair, side=side, qty=qty, price=price, order_type=OrderType.LIMIT_GTC,
                      post_only=True, role="entry", intent_seq=intent_seq, slice_index=slice_index)
        order.transition(OrderState.VALIDATED)
        self.state.pending_entries[cid] = order
        t0 = self.clock()
        order.t_send = t0
        order.transition(OrderState.SUBMITTED, at=t0)
        try:
            ack = self.venue.place_post_only(pair, side, qty, price, cid)
        except Exception as e:
            order.transition(OrderState.UNKNOWN)
            self.note_api_error("order", f"{type(e).__name__}: {e}")
            self._append("order", pair=pair, side=side, qty=qty, price=price, stop=stop,
                         risk_amount=abs(price - stop) * qty, client_id=cid, gate=None,
                         result="blocked", reason=f"submit unknown: {type(e).__name__}: {e}",
                         t_send=t0, spread_bps=spread, regime_at_submit=regime,
                         depth_at_touch_usd=depth, intent_seq=intent_seq, slice_index=slice_index,
                         order_type=OrderType.LIMIT_GTC.value, role="entry",
                         equity_before=self.state.equity, equity_after=self.state.equity)
            return EntryResult("unknown", qty=qty, client_ids=[cid], reason="submission unknown")

        if ack.state == OrderState.UNKNOWN:
            # Ambiguous submit (network/5xx/timeout): it may exist at the venue.
            # Keep the pending reservation and block resubmission; never call it rejected.
            order.transition(OrderState.UNKNOWN)
            self.note_api_error("order", ack.error or "ambiguous submit")
            self._append("order", pair=pair, side=side, qty=qty, price=price, stop=stop,
                         risk_amount=abs(price - stop) * qty, client_id=cid, gate=None,
                         result="blocked",
                         reason=f"ambiguous submit treated as UNKNOWN; no resubmission: {ack.error or 'no response'}",
                         t_send=t0, spread_bps=spread, regime_at_submit=regime,
                         depth_at_touch_usd=depth, intent_seq=intent_seq, slice_index=slice_index,
                         order_type=OrderType.LIMIT_GTC.value, role="entry",
                         equity_before=self.state.equity, equity_after=self.state.equity)
            return EntryResult("unknown", qty=qty, client_ids=[cid], reason="ambiguous submission")

        self.note_api_success()
        if ack.state == OrderState.REJECTED:
            order.transition(OrderState.REJECTED)
            self.state.pending_entries.pop(cid, None)
            self._append("order", pair=pair, side=side, qty=qty, price=price, stop=stop,
                         risk_amount=abs(price - stop) * qty, client_id=cid, gate=None,
                         result="rejected", outcome="rejected", reason=ack.error or "venue rejected",
                         t_send=t0, t_ack=self.clock(), spread_bps=spread, regime_at_submit=regime,
                         depth_at_touch_usd=depth, intent_seq=intent_seq, slice_index=slice_index,
                         order_type=OrderType.LIMIT_GTC.value, role="entry",
                         equity_before=self.state.equity, equity_after=self.state.equity)
            return EntryResult("rejected", qty=qty, client_ids=[cid], reason=ack.error or "venue rejected")

        order.order_id = ack.order_id
        t_ack = self.clock()
        order.t_ack = t_ack
        self.state.pending_entries.pop(cid, None)
        self.state.working_entries[cid] = order
        order.transition(OrderState.ACKNOWLEDGED, at=t_ack)
        order.transition(OrderState.WORKING)

        timeout = float(self.calib.timeout(pair, regime, spread, self.cfg))
        view = self.venue.wait_order(cid, timeout)
        if view is None:
            view = self.venue.get_order(cid)
        if view is None:
            self.state.api_unhealthy = True
            self._append("anomaly", pair=pair, side=side, qty=qty, price=price, stop=stop,
                         client_id=cid, result="blocked", reason="order state unavailable after acknowledgement",
                         spread_bps=spread, regime_at_submit=regime, intent_seq=intent_seq,
                         slice_index=slice_index)
            return EntryResult("unknown", qty=qty, client_ids=[cid], reason="order state unavailable")

        terminal_states = {OrderState.FILLED, OrderState.CANCELLED, OrderState.REJECTED}
        if view.state not in terminal_states:
            # Delayed ack/fill race: bounded re-read before declaring unresolved.
            for _ in range(3):
                self._sleep(0.05)
                try:
                    v2 = self.venue.get_order(cid)
                except Exception:
                    v2 = None
                if v2 is not None and v2.state in terminal_states:
                    view = v2
                    break
        if view.state not in terminal_states:
            # An order cannot be considered cancelled until the venue confirms it.
            # Leave it in working_entries; the unresolved mutation blocks new orders.
            self.state.api_unhealthy = True
            self._append("order", pair=pair, side=side, qty=qty, price=price, stop=stop,
                         risk_amount=abs(price - stop) * qty, client_id=cid, gate=None,
                         result="blocked",
                         reason=f"order unresolved after wait/cancel: venue state {view.state.value}; no resubmission",
                         t_send=t0, t_ack=t_ack, spread_bps=spread, regime_at_submit=regime,
                         depth_at_touch_usd=depth, timeout_sec=timeout, intent_seq=intent_seq,
                         slice_index=slice_index, order_type=OrderType.LIMIT_GTC.value,
                         role="entry", filled_qty=view.filled_qty or 0.0,
                         equity_before=self.state.equity, equity_after=self.state.equity)
            return EntryResult("unknown", qty=qty, client_ids=[cid],
                               reason=f"venue order unresolved: {view.state.value}")

        filled = min(qty, max(0.0, float(view.filled_qty or 0.0)))
        avg = view.avg_fill_price if view.avg_fill_price is not None else price
        if filled > 0:
            order.filled_qty = filled
            order.avg_fill_price = avg
            order.t_fill = view.t_fill or self.clock()
        if filled >= qty - 1e-12:
            order.transition(OrderState.FILLED, at=order.t_fill)
            outcome = "full"
        elif filled > 0:
            order.transition(OrderState.PARTIAL, at=order.t_fill)
            order.transition(OrderState.CANCEL_PENDING)
            order.transition(OrderState.CANCELLED)
            outcome = "partial"
        else:
            order.transition(OrderState.CANCEL_PENDING)
            order.transition(OrderState.CANCELLED)
            outcome = "cancelled"
        self.state.working_entries.pop(cid, None)

        if filled > 0:
            self._apply_entry_fill(pair, side, filled, avg, intent_seq, planned_total_qty, stop)

        t_fill = order.t_fill
        self._append(
            "order", pair=pair, side=side, qty=qty, price=price, stop=stop,
            risk_amount=abs(price - stop) * qty, client_id=cid, gate=None,
            result="filled" if filled > 0 else "blocked", outcome=outcome,
            t_send=t0, t_ack=t_ack, t_fill=t_fill,
            round_trip_ms=max(0.0, (t_ack - t0) * 1000.0),
            fill_latency_ms=(max(0.0, (t_fill - t_ack) * 1000.0) if t_fill is not None else None),
            spread_bps=spread, regime_at_submit=regime, depth_at_touch_usd=depth,
            timeout_sec=timeout, markout_5s_bps=view.markout_5s_bps,
            markout_30s_bps=view.markout_30s_bps, near_miss=view.near_miss,
            near_miss_drift_bps=view.near_miss_drift_bps,
            time_to_near_miss_sec=view.time_to_near_miss_sec,
            near_miss_event_ts=(t0 + view.time_to_near_miss_sec
                                if view.near_miss and view.time_to_near_miss_sec is not None else None),
            stop_state=(self.state.positions[pair].stop_state if pair in self.state.positions else "NONE"),
            exit_confirmed=(self.state.positions[pair].exit_confirmed if pair in self.state.positions else False),
            equity_before=self.state.equity, equity_after=self.state.equity,
            reason=("timeout/cancel" if outcome != "full" else ""),
            intent_seq=intent_seq, slice_index=slice_index,
            order_type=OrderType.LIMIT_GTC.value, role="entry",
            filled_qty=filled, avg_fill_price=avg if filled > 0 else None,
            fill_fraction=round(filled / qty, 6) if qty else 0.0,
            t_fill_sec=(max(0.0, (t_fill - t0)) if t_fill is not None else None),
        )
        if outcome == "cancelled" and filled == 0 and not self.state.halted:
            self.cancelled_makers.append({
                "client_id": cid, "pair": pair, "side": side.value,
                "limit_price": price, "cancel_ts": self.clock(),
                "intent_seq": intent_seq, "slice_index": slice_index,
            })
            fb = self._ioc_fallback(pair, side, qty, target_price, stop, intent_seq, planned_total_qty)
            if fb.filled_qty > 0 or fb.status in ("unknown", "blocked", "halted", "rejected"):
                return EntryResult(
                    status=fb.status, qty=qty, filled_qty=fb.filled_qty,
                    avg_fill_price=fb.avg_fill_price,
                    order_ids=([ack.order_id] if ack.order_id else []) + list(fb.order_ids),
                    client_ids=[cid] + list(fb.client_ids),
                    gate=fb.gate, reason=f"maker no-fill; {fb.reason}",
                    residual_qty=max(0.0, qty - fb.filled_qty),
                )
        return EntryResult(status=outcome, qty=qty, filled_qty=filled, avg_fill_price=avg if filled > 0 else None,
                           order_ids=[ack.order_id] if ack.order_id else [], client_ids=[cid],
                           residual_qty=max(0.0, qty - filled),
                           reason=("timeout/cancel" if outcome != "full" else ""))

    # ------------------------------------------------------------------ positions & stops
    def _apply_entry_fill(self, pair: str, side: Side, filled: float, avg_price: float,
                          intent_seq: int, planned_total_qty: float, stop_price: float) -> None:
        now = self.clock()
        pos = self.state.positions.get(pair)
        if pos is None:
            pos = Position(pair=pair, qty=0.0, avg_entry=avg_price, stop_price=stop_price,
                           planned_qty=planned_total_qty, intent_seq=intent_seq, opened_ts=now,
                           entry_equity=self.state.equity,
                           risk_amount=abs(avg_price - stop_price) * planned_total_qty)
            self.state.positions[pair] = pos
        total = pos.qty + filled
        if total > 0:
            pos.avg_entry = (pos.avg_entry * pos.qty + avg_price * filled) / total
        pos.qty = total
        self.state.mark(pair, avg_price)
        if not self._ensure_stop(pair):
            self._emergency_close(pair, "stop_unconfirmed_or_rejected")
        else:
            self._reconcile_position_stop(pair)

    def _try_place_stop(self, pair: str, pos: Position, qty: float, stop_price: float) -> str:
        """Return 'ok', 'rejected' (definitely not accepted), or 'unknown' (ambiguous)."""
        side = Side.SELL if pos.qty > 0 else Side.BUY
        buffer = float(self.cfg.stop_limit_buffer_bps) / 10000.0
        limit_price = round(stop_price * (1.0 - buffer), 10) if side == Side.SELL else round(stop_price * (1.0 + buffer), 10)
        cid = self._client_id(pair, side, pos.intent_seq, self._next_aux_index())
        try:
            ack = self.venue.place_stop_limit(pair, side, qty, stop_price, limit_price, cid)
        except Exception as e:
            # The stop may exist at the venue. Remember its client id so an
            # emergency close must cancel/reconcile it before selling.
            pos.stop_client_id = cid
            pos.stop_order_id = None
            pos.stop_price = stop_price
            pos.stop_qty = qty
            pos.stop_state = "SUBMITTED"
            self._append("alert", pair=pair, side=side, qty=qty, stop=stop_price,
                         client_id=cid, result="blocked", reason=f"stop placement exception: {type(e).__name__}: {e}",
                         order_type=OrderType.STOP_LIMIT_GTC.value, role="stop", stop_state="SUBMITTED")
            return "unknown"
        if ack.state == OrderState.REJECTED:
            self._append("order", pair=pair, side=side, qty=qty, price=limit_price, stop=stop_price,
                         client_id=cid, result="rejected", reason=ack.error or "stop rejected",
                         intent_seq=pos.intent_seq, order_type=OrderType.STOP_LIMIT_GTC.value,
                         role="stop", stop_state="REJECTED", t_send=self.clock())
            return "rejected"
        if ack.state == OrderState.UNKNOWN:
            pos.stop_client_id = cid
            pos.stop_order_id = None
            pos.stop_price = stop_price
            pos.stop_qty = qty
            pos.stop_state = "SUBMITTED"
            self._append("order", pair=pair, side=side, qty=qty, price=limit_price, stop=stop_price,
                         client_id=cid, result="blocked", reason=f"stop submit ambiguous: {ack.error or 'no response'}",
                         intent_seq=pos.intent_seq, order_type=OrderType.STOP_LIMIT_GTC.value,
                         role="stop", stop_state="SUBMITTED", t_send=self.clock())
            return "unknown"
        pos.stop_order_id = ack.order_id
        pos.stop_client_id = cid
        pos.stop_price = stop_price
        pos.stop_qty = qty
        pos.stop_filled_qty = 0.0
        pos.stop_state = "ACKNOWLEDGED"
        view = self.venue.get_order(cid)
        if view is not None and view.state not in (OrderState.REJECTED, OrderState.CANCELLED):
            pos.stop_state = "ACTIVE"
        self._append("order", pair=pair, side=side, qty=qty, price=limit_price, stop=stop_price,
                     client_id=cid, result="pass", reason="stop placed", intent_seq=pos.intent_seq,
                     order_type=OrderType.STOP_LIMIT_GTC.value, role="stop",
                     stop_state=pos.stop_state, t_send=self.clock(), t_ack=self.clock())
        return "ok"

    def _ensure_stop(self, pair: str) -> bool:
        pos = self.state.positions.get(pair)
        if pos is None or pos.qty <= 0:
            return True
        planned = self.state.planned_stops.get(pair)
        if planned is None:
            planned = pos.stop_price
        if planned is None:
            return False
        pos.stop_price = float(planned)
        # Already protected for the full current quantity.
        if pos.stop_state in ("ACTIVE", "ACKNOWLEDGED") and pos.stop_qty >= pos.qty - 1e-12:
            return True
        # If a stop exists but quantity is smaller than held, cancel/replace qty only (same price).
        if pos.stop_state in ("ACTIVE", "ACKNOWLEDGED") and pos.stop_client_id and pos.stop_qty < pos.qty - 1e-12:
            try:
                ok = self.venue.cancel_order(client_id=pos.stop_client_id)
                view = self.venue.get_order(pos.stop_client_id) if ok else None
            except Exception:
                ok, view = False, None
            if not ok or view is None or view.state not in (OrderState.CANCELLED, OrderState.REJECTED, OrderState.FILLED):
                return False  # old stop not confirmed terminal; emergency close will reconcile/cancel
            pos.stop_state = "NONE"
            pos.stop_client_id = None
            pos.stop_order_id = None
            pos.stop_qty = 0.0
            pos.stop_filled_qty = 0.0
        desired = pos.planned_qty if pos.planned_qty >= pos.qty else pos.qty
        r = self._try_place_stop(pair, pos, desired, pos.stop_price)
        if r == "ok":
            return True
        if r == "unknown":
            return False  # never submit a second stop while the first may exist
        # Venue may reject a stop larger than held inventory; fall back to held qty.
        if desired > pos.qty + 1e-12:
            pos.stop_state = "NONE"
            r2 = self._try_place_stop(pair, pos, pos.qty, pos.stop_price)
            if r2 == "ok":
                return True
            if r2 == "unknown":
                return False
        pos.stop_state = "REJECTED"
        return False

    def _reconcile_position_stop(self, pair: str) -> None:
        pos = self.state.positions.get(pair)
        if not pos or not pos.stop_client_id:
            return
        view = self.venue.get_order(pos.stop_client_id)
        if view is None:
            return
        raw = view.raw or {}
        if view.state == OrderState.UNKNOWN:
            self.state.api_unhealthy = True
            self._append("alert", pair=pair, side=Side.SELL, qty=pos.qty, stop=pos.stop_price,
                         reason="protective stop state UNKNOWN; attempting cancel/reconcile before any close",
                         stop_state=pos.stop_state, exit_confirmed=False)
            self._emergency_close(pair, "stop_state_unknown")
            return
        triggered = raw.get("trigger_status") == "STOP_TRIGGERED" or pos.stop_state == "TRIGGERED"
        # A stop may fill partially while still WORKING. Apply every incremental fill
        # before any timeout/emergency logic, so a later market close only sells the remainder.
        if view.state == OrderState.FILLED or float(view.filled_qty or 0.0) > float(pos.stop_filled_qty or 0.0):
            self._apply_stop_exit(pair, pos, view)
            if pair not in self.state.positions:
                return
        if triggered and view.state != OrderState.FILLED and pos.stop_state in ("ACTIVE", "ACKNOWLEDGED"):
            pos.stop_state = "TRIGGERED"
            pos.stop_triggered_ts = pos.stop_triggered_ts or self.clock()
            self._append("anomaly", pair=pair, side=Side.SELL, qty=pos.qty,
                         reason="stop triggered; exit fill not yet confirmed",
                         stop_state="TRIGGERED", exit_confirmed=False)
        if view.state == OrderState.FILLED:
            if pair in self.state.positions:
                self._append("alert", pair=pair, side=Side.SELL, qty=pos.qty, stop=pos.stop_price,
                             reason="stop order filled but residual position remains; closing residual at market",
                             stop_state=pos.stop_state, exit_confirmed=False)
                self._emergency_close(pair, "stop_filled_residual")
            return
        if view.state in (OrderState.CANCELLED, OrderState.REJECTED):
            if triggered:
                self._append("alert", pair=pair, side=Side.SELL, qty=pos.qty, stop=pos.stop_price,
                             reason="triggered exit order cancelled/expired/rejected; closing remainder at market",
                             stop_state=pos.stop_state, exit_confirmed=False)
                self._emergency_close(pair, "stop_exit_cancelled_or_expired")
            elif pair in self.state.positions:
                # A protective stop that never triggered disappeared. Re-place it at
                # the same (never wider) price, or close if that cannot be confirmed.
                self._append("alert", pair=pair, side=Side.SELL, qty=pos.qty, stop=pos.stop_price,
                             reason="protective stop missing/cancelled; re-placing at same price",
                             stop_state="NONE", exit_confirmed=False)
                pos.stop_state = "NONE"
                pos.stop_client_id = None
                pos.stop_order_id = None
                pos.stop_qty = 0.0
                pos.stop_filled_qty = 0.0
                if not self._ensure_stop(pair):
                    self._emergency_close(pair, "stop_reprotect_failed")
            return
        if (pos.stop_state in ("TRIGGERED", "EXIT_SUBMITTED") and pos.stop_triggered_ts is not None
                and pair in self.state.positions
                and self.clock() - pos.stop_triggered_ts > float(self.cfg.stop_exit_timeout_sec)):
            self._append("alert", pair=pair, side=Side.SELL, qty=pos.qty,
                         reason="stop-limit exit not filled within stop_exit_timeout_sec; escalating",
                         stop_state="TRIGGERED", exit_confirmed=False)
            self._emergency_close(pair, "stop_exit_timeout")

    def _apply_stop_exit(self, pair: str, pos: Position, view: VenueOrderView) -> float:
        """Apply incremental stop fills (cumulative filled_qty from the venue view)."""
        cum = max(float(view.filled_qty or 0.0), float(pos.stop_filled_qty or 0.0))
        filled = min(pos.qty, max(0.0, cum - float(pos.stop_filled_qty or 0.0)))
        if filled <= 0:
            return 0.0
        pos.stop_filled_qty = cum
        pos.qty -= filled
        pos.exit_avg_price = view.avg_fill_price
        pos.exit_ts = view.t_fill or self.clock()
        pos.stop_state = "EXIT_SUBMITTED" if pos.qty > 1e-12 else "EXIT_FILLED"
        if pos.qty > 1e-12:
            pos.stop_triggered_ts = pos.stop_triggered_ts or pos.exit_ts or self.clock()
        pos.exit_confirmed = pos.qty <= 1e-12
        if pos.exit_confirmed:
            pos.stop_state = "CLOSED"
            self.state.positions.pop(pair, None)
            self.closed_positions.append(pos)
        self._append("close", pair=pair, side=Side.SELL, qty=filled, price=view.avg_fill_price,
                     stop=pos.stop_price, client_id=pos.stop_client_id, result="filled",
                     outcome=None, reason=("stop exit filled" if pos.exit_confirmed else "stop exit partial fill"),
                     t_fill=view.t_fill,
                     stop_state=pos.stop_state, exit_confirmed=pos.exit_confirmed,
                     intent_seq=pos.intent_seq, order_type=OrderType.STOP_LIMIT_GTC.value,
                     role="exit", intent="exit",
                     filled_qty=filled, avg_fill_price=view.avg_fill_price,
                     equity_before=self.state.equity, equity_after=self.state.equity)
        return filled

    def poll_position_exits(self) -> int:
        """Reconcile stop/exit fills; a triggered stop is not a closed position until filled."""
        closed = 0
        for pair in list(self.state.positions.keys()):
            pos = self.state.positions.get(pair)
            if pos is None:
                continue
            if pos.stop_client_id:
                self._reconcile_position_stop(pair)
                if pair not in self.state.positions:
                    closed += 1
            if pair in self.state.positions and pos.qty > 0:
                # Position without active stop beyond max_unprotected_sec is closed at market.
                # A TRIGGERED stop has an exit in progress; its own stop_exit_timeout_sec
                # escalation (above) applies instead of the unprotected-position window.
                if (pos.stop_state in ("NONE", "SUBMITTED", "ACKNOWLEDGED", "REJECTED")
                        and (self.clock() - pos.opened_ts) > float(self.cfg.max_unprotected_sec)):
                    self._emergency_close(pair, "unprotected_exposure_breach")
                    if pair not in self.state.positions:
                        closed += 1
        return closed

    def _emergency_close(self, pair: str, reason: str) -> bool:
        pos = self.state.positions.get(pair)
        if pos is None or pos.qty <= 1e-12:
            return True
        # Never sell into a protective stop that may still be live: reconcile
        # incremental stop fills, cancel the stop, and require terminal confirmation
        # before sending the market close. If stop state cannot be verified, halt
        # instead of risking an oversell.
        if pos.stop_client_id:
            try:
                sv = self.venue.get_order(pos.stop_client_id)
            except Exception as e:
                self.state.halted = True
                self._append("alert", pair=pair, side=Side.SELL, qty=pos.qty,
                             reason=f"emergency close: cannot read stop state: {type(e).__name__}: {e}",
                             stop_state=pos.stop_state, exit_confirmed=False)
                self.notifier.notify("stop_state_unverified", {"pair": pair, "reason": reason})
                return False
            if sv is None:
                self.state.halted = True
                self._append("alert", pair=pair, side=Side.SELL, qty=pos.qty,
                             reason="emergency close: protective stop state unknown; refusing blind market sell",
                             stop_state=pos.stop_state, exit_confirmed=False)
                self.notifier.notify("stop_state_unverified", {"pair": pair, "reason": reason})
                return False
            if float(sv.filled_qty or 0.0) > float(pos.stop_filled_qty or 0.0):
                self._apply_stop_exit(pair, pos, sv)
                if pair not in self.state.positions or pos.qty <= 1e-12:
                    return True
            if sv.state not in (OrderState.FILLED, OrderState.CANCELLED, OrderState.REJECTED):
                try:
                    self.venue.cancel_order(client_id=pos.stop_client_id)
                except Exception:
                    pass
                try:
                    sv = self.venue.get_order(pos.stop_client_id)
                except Exception:
                    sv = None
                if sv is None:
                    self.state.halted = True
                    self._append("alert", pair=pair, side=Side.SELL, qty=pos.qty,
                                 reason="emergency close: stop cancel unconfirmed (state unavailable); no market sell",
                                 stop_state=pos.stop_state, exit_confirmed=False)
                    self.notifier.notify("stop_cancel_unconfirmed", {"pair": pair, "reason": reason})
                    return False
                if float(sv.filled_qty or 0.0) > float(pos.stop_filled_qty or 0.0):
                    self._apply_stop_exit(pair, pos, sv)
                    if pair not in self.state.positions or pos.qty <= 1e-12:
                        return True
                if sv.state not in (OrderState.FILLED, OrderState.CANCELLED, OrderState.REJECTED):
                    self.state.halted = True
                    self._append("alert", pair=pair, side=Side.SELL, qty=pos.qty,
                                 reason=f"emergency close: stop still non-terminal ({sv.state.value}); no market sell",
                                 stop_state=pos.stop_state, exit_confirmed=False)
                    self.notifier.notify("stop_cancel_unconfirmed", {"pair": pair, "reason": reason})
                    return False
            pos.stop_state = "NONE"
            pos.stop_client_id = None
            pos.stop_order_id = None
            pos.stop_qty = 0.0
        # F-20 EMERGENCY_CLOSE: retry reduce-only market IOC until flat or exhausted.
        attempts = max(1, int(self.cfg.emergency_close_attempts))
        interval = float(self.cfg.emergency_close_interval_sec)
        last_cid = None
        for attempt in range(1, attempts + 1):
            qty = pos.qty
            if qty <= 1e-12:
                return True
            cid = self._client_id(pair, Side.SELL, pos.intent_seq, self._next_aux_index())
            last_cid = cid
            try:
                self.venue.place_market_ioc(pair, Side.SELL, qty, cid, reduce_only=True)
                view = self.venue.get_order(cid) or self.venue.wait_order(cid, 5.0)
            except Exception as e:
                self._append("alert", pair=pair, side=Side.SELL, qty=qty, client_id=cid,
                             result="blocked",
                             reason=f"emergency close attempt {attempt}/{attempts} failed: {type(e).__name__}: {e}",
                             exit_confirmed=False)
                if attempt < attempts:
                    self._sleep(interval)
                continue
            filled = min(qty, float(view.filled_qty or 0.0)) if view else 0.0
            if filled > 0:
                pos.qty -= filled
                pos.exit_avg_price = view.avg_fill_price if view else None
                pos.exit_ts = view.t_fill if view else self.clock()
                pos.stop_state = "EXIT_FILLED" if pos.qty <= 1e-12 else "EXIT_SUBMITTED"
                pos.exit_confirmed = pos.qty <= 1e-12
                if pos.exit_confirmed:
                    pos.stop_state = "CLOSED"
                    self.state.positions.pop(pair, None)
                    self.closed_positions.append(pos)
                self._append("close", pair=pair, side=Side.SELL, qty=filled,
                             price=(view.avg_fill_price if view else None), stop=pos.stop_price,
                             client_id=cid, result="filled", reason=reason,
                             stop_state=pos.stop_state, exit_confirmed=pos.exit_confirmed,
                             intent_seq=pos.intent_seq, order_type=OrderType.MARKET_IOC.value,
                             role="exit", intent="exit",
                             filled_qty=filled, avg_fill_price=(view.avg_fill_price if view else None),
                             t_fill=(view.t_fill if view else None),
                             equity_before=self.state.equity, equity_after=self.state.equity)
                if pos.exit_confirmed:
                    return True
            if attempt < attempts:
                self._append("alert", pair=pair, side=Side.SELL, qty=pos.qty, client_id=cid,
                             result="blocked",
                             reason=f"emergency close attempt {attempt}/{attempts} did not flatten; retrying",
                             exit_confirmed=False)
                self._sleep(interval)
            else:
                self._append("alert", pair=pair, side=Side.SELL, qty=pos.qty, client_id=cid,
                             result="blocked",
                             reason=f"emergency close attempt {attempt}/{attempts} did not flatten",
                             exit_confirmed=False)
        if pos.qty <= 1e-12:
            return True
        self.state.halted = True
        self._append("alert", pair=pair, side=Side.SELL, qty=pos.qty, client_id=last_cid,
                     result="blocked",
                     reason=f"emergency close exhausted {attempts} attempts; residual position remains ({reason})",
                     exit_confirmed=False)
        self._append("halt", pair=pair, result="blocked", reason="unprotected_residual",
                     equity_before=self.state.equity, equity_after=self.state.equity)
        self.notifier.notify("emergency_close_incomplete",
                             {"pair": pair, "reason": reason, "residual_qty": pos.qty})
        return False

    def _cancel_one_entry(self, cid: str) -> bool:
        """Cancel one working ENTRY order; release its reservation only on confirmed terminal state."""
        o = self.state.working_entries.get(cid)
        if o is None or o.role != "entry":
            return False
        try:
            ok = self.venue.cancel_order(client_id=cid)
        except Exception:
            ok = False
        view = None
        try:
            view = self.venue.get_order(cid)
        except Exception:
            view = None
        if (ok and view is not None and view.state == OrderState.CANCELLED
                and float(view.filled_qty or 0.0) <= float(o.filled_qty or 0.0) + 1e-12):
            try:
                o.transition(OrderState.CANCEL_PENDING)
                o.transition(OrderState.CANCELLED)
            except Exception:
                pass
            self.state.working_entries.pop(cid, None)
            return True
        self._append("alert", pair=o.pair, client_id=cid, result="blocked",
                     reason=f"entry cancel unconfirmed (venue state {view.state.value if view else 'unknown'}); reservation retained",
                     exit_confirmed=False)
        return False

    def _cancel_open_entries(self, pair: str) -> None:
        """Engine-internal: cancel working ENTRY orders for a pair (never stops/exits)."""
        for cid, o in list(self.state.working_entries.items()):
            if o.pair == pair and o.role == "entry":
                self._cancel_one_entry(cid)

    # ---- agent-scoped cancel authority (v4.1 F-01) ----
    def agent_cancel_entry(self, client_id: str) -> bool:
        """Agent-facing cancel: only entry orders proposed in this run; stops/risk orders refused."""
        o = self.state.working_entries.get(client_id)
        if (o is None or o.role != "entry" or not client_id.startswith(self.run_id + "-")):
            self._append("anomaly", client_id=client_id, result="blocked",
                         reason="cancel authority refused: not an entry order of this run; stops/risk-managed orders cannot be cancelled")
            return False
        return self._cancel_one_entry(client_id)

    def agent_cancel_all_entries(self, pair: str) -> bool:
        """Agent-facing cancel_all: entry orders only; protective stops are untouched."""
        if pair not in self.cfg.universe:
            self._append("anomaly", pair=pair, result="blocked", reason="cancel authority refused: pair not in universe")
            return False
        self._cancel_open_entries(pair)
        return True

    def flatten_all(self, reason: str) -> None:
        self.state.halted = True
        self._append("halt", result="blocked", reason=reason, equity_before=self.state.equity,
                     equity_after=self.state.equity)
        for pair in list(self.state.positions.keys()):
            self._emergency_close(pair, reason)
        try:
            for pair in self.cfg.universe:
                self.venue.cancel_all(pair)
        except Exception:
            pass
        self.notifier.notify("flatten_all", {"reason": reason, "run_id": self.run_id})

    def record_halt(self, reason: str) -> None:
        self.state.halted = True
        self._append("halt", result="blocked", reason=reason, equity_before=self.state.equity,
                     equity_after=self.state.equity)
        self.notifier.notify("halt", {"reason": reason, "run_id": self.run_id})

    def close_position(self, pair: str, reason: str = "signal_exit") -> bool:
        """Operator/session-facing reduce-only close, with the same stop safeguards as emergency close."""
        return self._emergency_close(pair, reason)

    def end_session(self) -> dict[str, Any]:
        """Cancel entries; flatten only if configured; reconcile; return final report."""
        for pair in self.cfg.universe:
            self._cancel_open_entries(pair)
        if self.cfg.flatten_at_session_end:
            for pair in list(self.state.positions.keys()):
                self._emergency_close(pair, "session_end_flatten")
            for pair in self.cfg.universe:
                try:
                    self.venue.cancel_all(pair)
                except Exception:
                    pass
        # Reconcile only on real account evidence; otherwise reconciled stays False.
        held = getattr(self.venue, "held", None)
        self._reconciled = (not self.state.api_unhealthy) and not self.state.all_open_orders()
        self._reconcile_delta_usd = 0.0
        if isinstance(held, dict):
            for pair in self.cfg.universe:
                internal = self.state.positions[pair].qty if pair in self.state.positions else 0.0
                actual = float(held.get(pair, 0.0))
                delta = abs(actual - internal)
                if delta > 1e-9:
                    self._reconciled = False
                    mark = self.state.marks.get(pair, 0.0)
                    self._reconcile_delta_usd += delta * mark
                    self._append("alert", pair=pair, reason="session-end position reconciliation mismatch",
                                 result="blocked", exit_confirmed=False)
        elif getattr(self.venue, "live", False) and hasattr(self.venue, "account_balances"):
            try:
                bals = self.venue.account_balances()
            except Exception as e:
                self._reconciled = False
                self._append("alert", reason=f"session-end account reconciliation failed: {type(e).__name__}: {e}",
                             result="blocked", exit_confirmed=False)
            else:
                for pair in self.cfg.universe:
                    base = pair.split("-")[0]
                    internal = self.state.positions[pair].qty if pair in self.state.positions else 0.0
                    actual = float(bals.get(base, 0.0))
                    delta = abs(actual - internal)
                    if delta > 1e-9:
                        self._reconciled = False
                        mark = self.state.marks.get(pair, 0.0)
                        self._reconcile_delta_usd += delta * mark
                        self._append("alert", pair=pair, reason="session-end account balance mismatch",
                                     result="blocked", exit_confirmed=False)
        else:
            # No account/venue snapshot source: cannot honestly claim reconciliation.
            self._reconciled = False
        report = self.final_report()
        return report

    def final_report(self) -> dict[str, Any]:
        start = self.state.day_start_equity
        end = self.state.equity
        pnl = end - start
        rows = self.audit.records(self.run_id)
        orders = [r for r in rows if r.get("action") == "order" and "outcome" in r]
        closed = self.closed_positions
        wins = [p for p in closed if (p.exit_avg_price or 0) > p.avg_entry]
        report = {
            "run_id": self.run_id,
            "window": {"started_ts": rows[0]["ts"] if rows else None,
                       "ended_ts": rows[-1]["ts"] if rows else None},
            "equity_start": start, "equity_end": end, "pnl": pnl,
            "return_pct": (pnl / start * 100.0) if start else 0.0,
            "trades": len([p for p in closed if p.exit_confirmed]),
            "win_rate": (len(wins) / len(closed)) if closed else 0.0,
            "avg_slippage_bps": None,
            "max_drawdown": max(0.0, self.state.day_peak - self.state.equity),
            "gates_blocked": sum(1 for r in rows if r.get("action") == "gate_check" and r.get("result") == "blocked"),
            "halted_by": next((r.get("reason") for r in reversed(rows) if r.get("action") == "halt"), None),
            "reconciled": self._reconciled and not self.state.api_unhealthy,
            "reconcile_delta_usd": self._reconcile_delta_usd,
            "attribution": [],
            "target": float(self.cfg.target_report_only),
            "target_reached": end >= float(self.cfg.target_report_only),
            "shortfall": max(0.0, float(self.cfg.target_report_only) - end),
        }
        self._append("report", result="pass", reason="final report generated",
                     equity_before=start, equity_after=end)
        return report
