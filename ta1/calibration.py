"""Calibration: fill-rate table construction, bootstrap timeouts, and §6.5 rules."""
from __future__ import annotations

import copy
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

from .buckets import base_from_timeout_key, base_key, spread_bucket, timeout_from_key
from .config import CalibrationParams, RiskConfig


def _iso_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


# ------------------------------- bootstrap -------------------------------
def bootstrap_params(cfg: RiskConfig, generated_utc: Optional[str] = None) -> CalibrationParams:
    """Write complete base-key timeouts from regime factors before any data exists.

    Each (pair, regime, spread-bucket) starts at base * factor. This is a starting
    point only; later moves come from the §6.5 step rules.
    """
    timeouts: dict[str, float] = {}
    for pair in cfg.universe:
        for regime, factor in cfg.regime_factors.items():
            t = float(cfg.maker_timeout_sec_base) * float(factor)
            t = int(t) if float(t).is_integer() else t
            for lo, hi in cfg.spread_buckets_bps:
                sample = (float(lo) + float(hi)) / 2.0
                timeouts[base_key(pair, regime, sample, cfg)] = t
    return CalibrationParams(
        timeouts_sec=timeouts, no_trade_buckets=[], fallback_ioc_max_slippage_bps=8.0,
        near_miss_horizon_sec=30.0, join_offset_bps={},
        generated_utc=generated_utc or _iso_now(), batch="bootstrap", batch_window=None,
    )


def write_bootstrap_params(path, cfg: RiskConfig, generated_utc: Optional[str] = None) -> CalibrationParams:
    p = bootstrap_params(cfg, generated_utc)
    import json
    from pathlib import Path
    Path(path).write_text(json.dumps(p.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return p


# ------------------------------- statistics -------------------------------
def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1.0 + z * z / n
    c = p + z * z / (2.0 * n)
    h = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n))
    return ((c - h) / d, (c + h) / d)


def median_or_none(xs: Iterable[Optional[float]]) -> Optional[float]:
    vals = sorted(float(x) for x in xs if x is not None)
    if not vals:
        return None
    m = len(vals) // 2
    return round(vals[m] if len(vals) % 2 else (vals[m - 1] + vals[m]) / 2.0, 2)


def mean_or_none(xs: Iterable[Optional[float]]) -> Optional[float]:
    vals = [float(x) for x in xs if x is not None]
    return round(sum(vals) / len(vals), 2) if vals else None


def _row_time(r: dict) -> float:
    for k in ("t_send", "ts", "t_quoted", "created_ts"):
        v = r.get(k)
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, str):
            try:
                return _parse_iso(v).timestamp()
            except ValueError:
                pass
    return 0.0


def dedup_by_client_id(rows: list[dict], window_sec: float = 120.0) -> list[dict]:
    """D-5: a retry of the same client_id within window_sec is one attempt."""
    seen: dict[str, float] = {}
    out: list[dict] = []
    for r in sorted(rows, key=_row_time):
        cid = r.get("client_id")
        t = _row_time(r)
        if cid and cid in seen and (t - seen[cid]) < window_sec:
            continue
        if cid:
            seen[cid] = t
        out.append(r)
    return out


def _fill_fraction(r: dict) -> Optional[float]:
    if r.get("fill_fraction") is not None:
        try:
            return max(0.0, min(1.0, float(r["fill_fraction"])))
        except (TypeError, ValueError):
            return None
    q = r.get("qty")
    fq = r.get("filled_qty")
    if isinstance(q, (int, float)) and q > 0 and isinstance(fq, (int, float)):
        return max(0.0, min(1.0, float(fq) / float(q)))
    if r.get("outcome") == "full":
        return 1.0
    if r.get("outcome") == "cancelled":
        return 0.0
    return None


def _regime_of(r: dict) -> Optional[str]:
    reg = r.get("regime_at_submit")
    if reg is None:
        reg = r.get("regime")
    return reg


def _intent_of(r: dict) -> Optional[str]:
    intent = r.get("intent")
    if intent is None:
        intent = r.get("role")
    return intent


def bucket_key_for(r: dict, cfg: RiskConfig) -> str:
    sb = spread_bucket(float(r["spread_bps"]), cfg)
    t = r["timeout_sec"]
    t = int(t) if float(t).is_integer() else float(t)
    reg = _regime_of(r)
    return f'{r["pair"]}|{reg}|spread:{sb}|timeout:{t}'


def build_fill_rate_table(rows: list[dict], cfg: RiskConfig, *, min_n: Optional[int] = None,
                          dedup_window_sec: Optional[float] = None,
                          generated_utc: Optional[str] = None,
                          batch_window: Optional[dict[str, str]] = None) -> dict[str, Any]:
    """Build the §6.3 fill-rate table from audit rows.

    v4.1: only `intent == "entry"` (legacy fallback: role) maker attempts enter
    the table; stops/exits are excluded. Rows with action == "order" and a
    non-rejected outcome; retries inside the dedup window collapse to one
    attempt. fill_rate = full / n with n = full + partial + cancelled.
    executed_fraction is separate and uses a normal-approximation CI (F-09).
    """
    min_n = cfg.calib_min_samples if min_n is None else min_n
    window = cfg.calib_dedup_window_sec if dedup_window_sec is None else dedup_window_sec
    order_rows = [r for r in rows if r.get("action") == "order" and "outcome" in r
                  and _intent_of(r) == "entry"]
    deduped = dedup_by_client_id(order_rows, window)
    attempts = [r for r in deduped if r.get("outcome") != "rejected"]
    for r in attempts:
        if _regime_of(r) is None:
            raise ValueError(f"attempt row missing regime: {r.get('client_id')}")
        for k in ("pair", "spread_bps", "timeout_sec", "outcome"):
            if k not in r:
                raise ValueError(f"attempt row missing {k}: {r.get('client_id')}")

    grouped: dict[str, list[dict]] = defaultdict(list)
    for r in attempts:
        grouped[bucket_key_for(r, cfg)].append(r)
    # Late shadow records (near-miss / markout) are attached to the maker attempt by client_id.
    near_miss_map = {r["client_id"]: r for r in rows
                     if r.get("action") == "near_miss" and r.get("client_id")}
    markout_map = {r["client_id"]: r for r in rows
                   if r.get("action") == "markout" and r.get("client_id")}
    nm_fields = ("near_miss", "near_miss_drift_bps", "time_to_near_miss_sec",
                 "near_miss_event_ts", "near_miss_discarded_stale")
    mk_fields = ("markout_5s_bps", "markout_30s_bps")

    buckets: dict[str, dict] = {}
    for key, rs in sorted(grouped.items()):
        merged = []
        for r in rs:
            rr = dict(r)
            nm = near_miss_map.get(r.get("client_id"))
            if nm:
                for k in nm_fields:
                    if k in nm:
                        rr[k] = nm[k]
            mk = markout_map.get(r.get("client_id"))
            if mk:
                for k in mk_fields:
                    if k in mk:
                        rr[k] = mk[k]
            merged.append(rr)
        rs = merged
        n = len(rs)
        full = sum(1 for r in rs if r.get("outcome") == "full")
        partial = sum(1 for r in rs if r.get("outcome") == "partial")
        cancelled = sum(1 for r in rs if r.get("outcome") == "cancelled")
        lo, hi = wilson(full, n)
        fr = [x for x in (_fill_fraction(r) for r in rs) if x is not None]
        ef = round(sum(fr) / len(fr), 3) if fr else None
        ef_ci = None
        if fr:
            mean_raw = sum(fr) / len(fr)
            if len(fr) >= 2:
                sd = math.sqrt(sum((x - mean_raw) ** 2 for x in fr) / (len(fr) - 1))
                half = 1.96 * sd / math.sqrt(len(fr))
                ef_ci = [round(max(0.0, mean_raw - half), 3), round(min(1.0, mean_raw + half), 3)]
        m30 = mean_or_none(r.get("markout_30s_bps") for r in rs)
        buckets[key] = {
            "n": n, "full": full, "partial": partial, "cancelled": cancelled,
            "rejected_excluded": True,
            "fill_rate": round(full / n, 3) if n else 0.0,
            "fill_rate_ci95": [round(lo, 3), round(hi, 3)],
            "executed_fraction": ef,
            "executed_fraction_ci95_normal": ef_ci,
            "median_t_fill_sec": median_or_none(r.get("t_fill_sec") for r in rs),
            "near_miss_rate": round(sum(1 for r in rs if r.get("near_miss")) / n, 3) if n else 0.0,
            "near_miss_discarded_stale": sum(int(r.get("near_miss_discarded_stale") or 0) for r in rs),
            "mean_markout_5s_bps": mean_or_none(r.get("markout_5s_bps") for r in rs),
            "mean_markout_30s_bps": m30,
            "markout_missing_nofill": sum(1 for r in rs if r.get("outcome") not in ("full", "partial")),
            "markout_missing_error": sum(1 for r in rs
                                         if r.get("outcome") in ("full", "partial")
                                         and r.get("markout_30s_bps") is None),
            "mean_round_trip_ms": mean_or_none(r.get("round_trip_ms") for r in rs),
            "sufficient": n >= min_n,
        }
    return {
        "generated_utc": generated_utc or _iso_now(),
        "n_attempts_total": len(attempts),
        "batch_window": batch_window,
        "min_n": min_n,
        "dedup_window_sec": window,
        "buckets": buckets,
    }


# ------------------------------- §6.5 rule engine -------------------------------
def _clip(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def step_timeout(t_cur: float, direction: str, cfg: RiskConfig) -> float:
    """One step, then the 0.7/0.3 blend, rounded and clipped to [T_min, T_max]."""
    if direction not in ("shorten", "lengthen"):
        raise ValueError(direction)
    frac = cfg.calib_step_pct / 100.0
    factor = (1.0 - frac) if direction == "shorten" else (1.0 + frac)
    cand = _clip(t_cur * factor, cfg.calib_t_min_sec, cfg.calib_t_max_sec)
    blended = 0.7 * cand + 0.3 * t_cur
    out = _clip(round(blended), cfg.calib_t_min_sec, cfg.calib_t_max_sec)
    return int(out) if float(out).is_integer() else out


def _windows_overlap(a: dict[str, str], b: dict[str, str]) -> bool:
    a0, a1 = _parse_iso(a["start"]), _parse_iso(a["end"])
    b0, b1 = _parse_iso(b["start"]), _parse_iso(b["end"])
    return a0 < b1 and b0 < a1


def apply_calibration_batch(table: dict, params: CalibrationParams, cfg: RiskConfig,
                            state: Optional[dict] = None, *, batch: Optional[str] = None,
                            batch_window: Optional[dict[str, str]] = None,
                            generated_utc: Optional[str] = None
                            ) -> tuple[CalibrationParams, dict[str, Any], dict[str, Any]]:
    """Apply §6.5 priorities to a fill-rate table.

    Deterministic order: P1 insufficient -> no change; P2 negative markout ->
    widen join only (never lengthen); P3 low fill-rate -> shorten; P4 high
    near-miss -> lengthen; P5 slack fill-rate + acceptable markout -> lengthen.
    One timeout rule per bucket per batch, then the 0.7/0.3 blend.
    """
    st = copy.deepcopy(state or {})
    st.setdefault("buckets", {})
    st.setdefault("batch_windows", [])
    if batch_window is not None:
        if cfg.calib_require_nonoverlap_batches:
            for prev in st["batch_windows"]:
                if _windows_overlap(batch_window, prev):
                    raise ValueError(f"batch window overlaps previous batch: {prev}")
        if getattr(cfg, "calib_batch_calendar_aligned", True):
            s = _parse_iso(batch_window["start"]).astimezone(timezone.utc)
            e = _parse_iso(batch_window["end"]).astimezone(timezone.utc)
            if (s.weekday() != 0 or s.hour != 0 or s.minute != 0 or s.second != 0
                    or e - s != timedelta(days=7)):
                raise ValueError("batch window must be calendar-aligned [Mon 00:00 UTC, next Mon 00:00 UTC)")

    newp = copy.deepcopy(params)
    newp.timeouts_sec = dict(params.timeouts_sec)
    newp.no_trade_buckets = list(dict.fromkeys(params.no_trade_buckets))
    newp.join_offset_bps = dict(params.join_offset_bps)
    newp.generated_utc = generated_utc or _iso_now()
    newp.batch = batch or newp.batch
    newp.batch_window = batch_window or newp.batch_window

    actions: list[dict] = []
    changed: list[str] = []
    change_units: set[str] = set()
    join_changes: list[str] = []
    markout_worse = False
    new_no_trade: list[dict] = []
    alerts: list[str] = []
    warnings: list[str] = []
    markout_neg_threshold = -(float(cfg.maker_fee_bps_assumed) + 2.0)

    for key, b in sorted(table.get("buckets", {}).items()):
        base = base_from_timeout_key(key)
        pair = base.split("|", 1)[0]
        prev = st["buckets"].get(base, {"neg_batches": 0, "widened_batches": 0, "cb_batches": 0, "last_markout": None})
        prev = dict(prev)
        prev_markout = prev.get("last_markout")

        if base not in newp.timeouts_sec:
            actions.append({"bucket": key, "base": base, "rule": "skip", "reason": "no current base-key timeout"})
            continue
        t_cur = float(newp.timeouts_sec[base])
        tb = timeout_from_key(key)
        if tb is None or abs(float(tb) - t_cur) > 1e-9:
            actions.append({"bucket": key, "base": base, "rule": "skip", "reason": "historical timeout cohort"})
            continue

        n = int(b.get("n", 0))
        if not b.get("sufficient", n >= cfg.calib_min_samples):
            prev["tmin_low_batches"] = 0
            prev["tmin_batch"] = None
            st["buckets"][base] = prev
            actions.append({"bucket": key, "base": base, "rule": "P1", "reason": "insufficient", "n": n})
            continue

        markout = b.get("mean_markout_30s_bps")
        if markout is not None:
            prev["last_markout"] = markout
        neg = markout is not None and markout < markout_neg_threshold
        cb = markout is not None and markout < cfg.calib_markout_negative_bps
        if markout is not None:
            prev["neg_batches"] = int(prev.get("neg_batches", 0)) + 1 if neg else 0
            prev["cb_batches"] = int(prev.get("cb_batches", 0)) + 1 if cb else 0
        # A missing markout never fires P2 or P5.
        cur_neg_batches = int(prev.get("neg_batches", 0))
        cur_cb_batches = int(prev.get("cb_batches", 0))

        # Circuit breaker: two consecutive batches below calib_markout_negative_bps.
        if cur_cb_batches >= 2:
            # v4.1 F-25 pick-off stress expects the widened-join flag to be set
            # after two negative batches too. Apply it if not already active; the
            # no-trade bucket below still blocks quoting.
            if float(newp.join_offset_bps.get(pair, 0.0)) == 0.0 and cur_neg_batches >= 2:
                newp.join_offset_bps[pair] = float(cfg.calib_widened_join_bps)
                join_changes.append(pair)
                change_units.add(f"pair:{pair}")
            if base not in newp.no_trade_buckets:
                newp.no_trade_buckets.append(base)
                new_no_trade.append({"base": base, "reason": "circuit_breaker", "n": n})
                change_units.add(base)
                alerts.append(f"circuit breaker: {base} markout {markout} bps for 2 batches")
            actions.append({"bucket": key, "base": base, "rule": "circuit_breaker", "reason": "no_trade added", "markout": markout})
            st["buckets"][base] = prev
            continue

        widened = int(prev.get("widened_batches", 0))
        offset = float(newp.join_offset_bps.get(pair, 0.0))
        if markout is not None:
            if neg:
                if offset > 0:
                    widened += 1
                    if widened >= 2:
                        if base not in newp.no_trade_buckets:
                            newp.no_trade_buckets.append(base)
                            new_no_trade.append({"base": base, "reason": "widened_still_negative", "n": n})
                            change_units.add(base)
                            alerts.append(f"widened join still negative for {base}; no_trade added")
                        actions.append({"bucket": key, "base": base, "rule": "P2a-escalate", "reason": "no_trade added"})
                        prev["widened_batches"] = widened
                        st["buckets"][base] = prev
                        continue
                elif cur_neg_batches >= 2:
                    # P2: widen the join for this pair; do not change timeout.
                    newp.join_offset_bps[pair] = float(cfg.calib_widened_join_bps)
                    join_changes.append(pair)
                    change_units.add(f"pair:{pair}")
                    widened = 0
                    actions.append({"bucket": key, "base": base, "rule": "P2a", "reason": "widen join", "join_offset_bps": newp.join_offset_bps[pair]})
                    prev["widened_batches"] = widened
                    st["buckets"][base] = prev
                    continue
            else:
                widened = 0
        prev["widened_batches"] = widened

        # P2: negative markout with only one batch: do not lengthen; no timeout change.
        if neg:
            actions.append({"bucket": key, "base": base, "rule": "P2", "reason": "negative markout; no lengthen", "markout": markout})
            st["buckets"][base] = prev
            continue

        # P3 / P4 / P5 normally apply only when markout is not negative.
        lo = float(b["fill_rate_ci95"][0])
        ef = b.get("executed_fraction")
        rule = None
        direction = None
        reason = ""
        if lo < cfg.calib_fill_rate_floor and (ef is None or ef <= cfg.calib_fill_rate_floor):
            rule, direction, reason = "P3", "shorten", "fill_rate too low"
        elif lo < cfg.calib_fill_rate_floor:
            actions.append({"bucket": key, "base": base, "rule": "P3-hold", "reason": "low full-fill rate but executed_fraction above floor", "n": n, "executed_fraction": ef})
            st["buckets"][base] = prev
            continue
        elif b.get("near_miss_rate", 0.0) > cfg.calib_near_miss_high:
            rule, direction, reason = "P4", "lengthen", "near-miss high"
        elif (lo > cfg.calib_fill_rate_ceiling and markout is not None
              and markout > -float(cfg.maker_fee_bps_assumed)):
            rule, direction, reason = "P5", "lengthen", "fill-rate slack with acceptable markout"

        if rule is None:
            actions.append({"bucket": key, "base": base, "rule": None, "reason": "no change", "n": n})
            st["buckets"][base] = prev
            continue

        if direction == "shorten" and t_cur <= cfg.calib_t_min_sec:
            if getattr(cfg, "calib_p3_requires_two_batches_at_tmin", True) and base not in newp.no_trade_buckets:
                prev_batch = st.get("last_batch")
                cnt = (int(prev.get("tmin_low_batches", 0)) + 1
                       if prev.get("tmin_batch") == prev_batch and prev_batch is not None else 1)
                prev["tmin_low_batches"] = cnt
                prev["tmin_batch"] = newp.batch
                if cnt < 2:
                    actions.append({"bucket": key, "base": base, "rule": "P3-at-min-pending",
                                    "reason": f"at T_min; low fill-rate batch {cnt}/2 before no_trade", "n": n})
                    st["buckets"][base] = prev
                    continue
            if base not in newp.no_trade_buckets:
                newp.no_trade_buckets.append(base)
                new_no_trade.append({"base": base, "reason": "P3_at_t_min", "n": n})
                change_units.add(base)
                alerts.append(f"P3 at T_min for {base}; no_trade added")
            actions.append({"bucket": key, "base": base, "rule": rule, "reason": "at T_min -> no_trade", "n": n})
            st["buckets"][base] = prev
            continue

        t_new = step_timeout(t_cur, direction, cfg)
        if t_new != t_cur:
            newp.timeouts_sec[base] = t_new
            changed.append(base)
            change_units.add(base)
            if prev_markout is not None and markout is not None and markout < prev_markout:
                markout_worse = True
            actions.append({"bucket": key, "base": base, "rule": rule, "reason": reason,
                            "t_old": t_cur, "t_new": t_new, "n": n, "fill_rate": b.get("fill_rate"),
                            "markout": markout, "prev_markout": prev_markout})
        else:
            actions.append({"bucket": key, "base": base, "rule": rule, "reason": "clipped no change", "n": n})
        st["buckets"][base] = prev

    if len(change_units) > 2:
        warnings.append(f"{len(change_units)} buckets/pairs would change; operator checklist says <=2 — review before committing")
    if batch_window is not None:
        st["batch_windows"].append(batch_window)
    st["last_batch"] = newp.batch
    st["last_generated_utc"] = newp.generated_utc

    # Operator checklist (informational; operator commits params.json).
    changed_n = {
        base_from_timeout_key(k): b.get("n", 0)
        for k, b in table.get("buckets", {}).items()
        if base_from_timeout_key(k) in changed
    }
    nonoverlap = all(
        not _windows_overlap(st["batch_windows"][i], st["batch_windows"][j])
        for i in range(len(st["batch_windows"])) for j in range(i + 1, len(st["batch_windows"]))
    )
    old_keys = set(params.to_dict()); new_keys = set(newp.to_dict())
    allowed_param_keys = {"timeouts_sec", "no_trade_buckets", "join_offset_bps", "generated_utc", "batch", "batch_window"}
    other_param_changed = any(
        params.to_dict().get(k) != newp.to_dict().get(k) for k in (old_keys | new_keys) - allowed_param_keys
    )
    checklist = {
        "changed_buckets_have_min_samples": all(n >= cfg.calib_min_samples for n in changed_n.values()),
        "at_most_2_buckets_changed": len(change_units) <= 2,
        "no_changed_bucket_markout_worse": not markout_worse,
        "every_no_trade_add_has_n_ge_min": all(x["n"] >= cfg.calib_min_samples for x in new_no_trade),
        "no_trade_diff_only_expected_keys": not other_param_changed,
        "batch_windows_nonoverlap": nonoverlap,
        "markout_missing_reported": all(
            "markout_missing_nofill" in b and "markout_missing_error" in b
            for b in table.get("buckets", {}).values()
        ),
    }
    report = {
        "batch": newp.batch, "generated_utc": newp.generated_utc, "batch_window": batch_window,
        "table_generated_utc": table.get("generated_utc"),
        "changed": changed, "join_changes": join_changes, "new_no_trade": new_no_trade,
        "alerts": alerts, "warnings": warnings,
        "actions": actions, "operator_checklist": checklist,
        "params": newp.to_dict(),
    }
    return newp, report, st
