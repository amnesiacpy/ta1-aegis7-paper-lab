"""
TA-1 AEGIS-7 — local paper-mode demo (FastAPI).

WHAT THIS IS
  A runnable, honest paper-trading service:
    - Live Kraken PUBLIC Spot market data (public endpoints only; no API keys).
    - Simulated account equity, simulated fills, simulated PnL.
    - Strategy + risk engines with a hard kill switch.
    - Append-only audit ledger (JSONL) you can inspect and reconcile.

WHAT THIS IS NOT
  It is NOT connected to any Kraken exchange account, demo/UAT environment,
  or real money. Every fill in this process is simulated by this code.

HONESTY RULES BAKED IN
  - `mode` is always "PAPER_SIMULATED" and is returned on every endpoint.
  - No code path pretends an internally simulated fill is an exchange fill.
  - Kraken UAT/demo execution is a separate mode ("KRAKEN_UAT") that is
    deliberately NOT wired here until Kraken provisions the environment and
    you supply credentials. Until then the API refuses to claim it.

RUN (local)
  pip install fastapi uvicorn httpx
  uvicorn main:app --host 127.0.0.1 --port 8000

ENV (all optional, all public/simulated)
  AEGIS_SYMBOLS=XXBTZUSD,ETHUSD     comma-separated Kraken public pairs
  AEGIS_EQUITY=100000               starting simulated equity
  AEGIS_POLL_SECONDS=5              public ticker poll interval
  AEGIS_AUDIT_PATH=./audit.jsonl    append-only audit ledger path
  AEGIS_MAX_GROSS=2.0               max gross exposure x equity
  AEGIS_MAX_POS_PCT=0.50            max single-position weight of equity
  AEGIS_DAILY_LOSS_HALT=0.05        daily loss fraction -> auto halt
  AEGIS_ENABLE_UAT=0                must stay 0 in this build (see below)
"""

from __future__ import annotations

import asyncio
import json
import hashlib
import math
import os
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Optional

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles

# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

def _env_list(name: str, default: str) -> List[str]:
    raw = os.getenv(name, default)
    return [s.strip() for s in raw.split(",") if s.strip()]

SYMBOLS = _env_list("AEGIS_SYMBOLS", "XXBTZUSD,ETHUSD")
EQUITY0 = float(os.getenv("AEGIS_EQUITY", "100000"))
POLL_SECONDS = float(os.getenv("AEGIS_POLL_SECONDS", "5"))
AUDIT_PATH = os.getenv("AEGIS_AUDIT_PATH", "./audit.jsonl")
MAX_GROSS = float(os.getenv("AEGIS_MAX_GROSS", "2.0"))
MAX_POS_PCT = float(os.getenv("AEGIS_MAX_POS_PCT", "0.50"))
DAILY_LOSS_HALT = float(os.getenv("AEGIS_DAILY_LOSS_HALT", "0.05"))
ENABLE_UAT = os.getenv("AEGIS_ENABLE_UAT", "0") == "1"

KRAKEN_TICKER = "https://api.kraken.com/0/public/Ticker"

# --------------------------------------------------------------------------
# Core state
# --------------------------------------------------------------------------

@dataclass
class Position:
    qty: float = 0.0
    avg_price: float = 0.0
    mark: float = 0.0

    def market_value(self) -> float:
        return self.qty * self.mark

    def unrealized(self) -> float:
        return (self.mark - self.avg_price) * self.qty if self.qty else 0.0


@dataclass
class State:
    mode: str = "PAPER_SIMULATED"
    equity: float = EQUITY0
    cash: float = EQUITY0
    positions: Dict[str, Position] = field(default_factory=dict)
    last_price: Dict[str, float] = field(default_factory=dict)
    prices: Dict[str, Deque[float]] = field(default_factory=lambda: {s: deque(maxlen=200) for s in SYMBOLS})
    kill_switch: bool = False
    kill_reason: Optional[str] = None
    day_start_equity: float = EQUITY0
    day: str = time.strftime("%Y-%m-%d")
    equity_curve: Deque[Dict[str, float]] = field(default_factory=lambda: deque(maxlen=2000))
    started_at: float = field(default_factory=time.time)
    last_tick_at: Optional[float] = None
    last_poll_error: Optional[str] = None
    seq: int = 0

state = State()
LAST_AUDIT_HASH = "0" * 64
LEDGER_OK = True

# --------------------------------------------------------------------------
# Audit ledger (append-only JSONL)
# --------------------------------------------------------------------------

def _canonical(record: Dict) -> bytes:
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def verify_and_restore_ledger() -> None:
    """Verify the append-only SHA-256 chain and restore the durable halt state."""
    global LAST_AUDIT_HASH, LEDGER_OK
    prev = "0" * 64
    last_seq = 0
    halted = False
    halt_reason = None
    path = os.path.abspath(AUDIT_PATH)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as fh:
            for line_no, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                rec = json.loads(line)
                supplied = rec.pop("hash", None)
                if rec.get("prev_hash") != prev or rec.get("seq") != last_seq + 1:
                    raise ValueError(f"audit chain sequence/link failure at line {line_no}")
                expected = hashlib.sha256(prev.encode("ascii") + _canonical(rec)).hexdigest()
                if supplied != expected:
                    raise ValueError(f"audit chain hash mismatch at line {line_no}")
                prev = supplied
                last_seq = rec["seq"]
                if rec.get("event") == "kill_switch":
                    halted = True
                    halt_reason = rec.get("reason", "persisted_kill")
                elif rec.get("event") == "resume":
                    halted = False
                    halt_reason = None
    state.seq = last_seq
    state.kill_switch = halted
    state.kill_reason = halt_reason
    LAST_AUDIT_HASH = prev
    LEDGER_OK = True


def audit(event: str, **fields) -> None:
    """Append a canonical, hash-chained record; halt on any persistence error."""
    global LAST_AUDIT_HASH, LEDGER_OK
    if not LEDGER_OK:
        state.kill_switch = True
        state.kill_reason = "audit_integrity_or_write_failure"
        return
    rec = {
        "seq": state.seq + 1,
        "ts": time.time(),
        "monotonic_ns": time.monotonic_ns(),
        "event": event,
        "mode": state.mode,
        "simulated": True,
        "venue": "PAPER_SIMULATED",
        "prev_hash": LAST_AUDIT_HASH,
        **fields,
    }
    digest = hashlib.sha256(LAST_AUDIT_HASH.encode("ascii") + _canonical(rec)).hexdigest()
    rec["hash"] = digest
    try:
        os.makedirs(os.path.dirname(os.path.abspath(AUDIT_PATH)), exist_ok=True)
        with open(AUDIT_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, sort_keys=True, separators=(",", ":")) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        state.seq += 1
        LAST_AUDIT_HASH = digest
    except OSError as exc:
        import sys
        print(f"[AEGIS] AUDIT WRITE FAILED: {exc!r}", file=sys.stderr)
        LEDGER_OK = False
        state.kill_switch = True
        state.kill_reason = "audit_write_failed"

# --------------------------------------------------------------------------
# Risk engine
# --------------------------------------------------------------------------

def total_market_value() -> float:
    return sum(p.market_value() for p in state.positions.values())

def total_equity() -> float:
    return state.cash + total_market_value()

def gross_exposure_ratio() -> float:
    eq = total_equity()
    return (total_market_value() / eq) if eq > 0 else 0.0

def cvar_ests(prices: Deque[float], alpha: float = 0.95) -> Optional[float]:
    """Simple historical CVaR of simple returns (paper-only, illustrative)."""
    xs = list(prices)
    if len(xs) < 30:
        return None
    rets = [(xs[i] / xs[i - 1] - 1.0) for i in range(1, len(xs)) if xs[i - 1] > 0]
    if not rets:
        return None
    rets.sort()
    k = max(1, int(math.ceil((1 - alpha) * len(rets))))
    tail = rets[:k]
    return sum(tail) / len(tail)

def risk_check(symbol: str, side: str, notional: float) -> Optional[str]:
    """Return reason string if the order is rejected by risk limits."""
    if state.kill_switch:
        return f"kill_switch:{state.kill_reason or 'active'}"
    eq = total_equity()
    if eq <= 0:
        return "equity_nonpositive"
    # daily loss halt
    if (eq - state.day_start_equity) / state.day_start_equity <= -DAILY_LOSS_HALT:
        return "daily_loss_halt"
    # single-position cap (post-trade, worst case on buy)
    pos = state.positions.get(symbol, Position())
    prospective = pos.market_value() + (notional if side == "buy" else 0.0)
    if prospective / eq > MAX_POS_PCT:
        return "max_position_pct"
    # gross exposure cap
    gross = total_market_value() + (notional if side == "buy" else 0.0)
    if gross / eq > MAX_GROSS:
        return "max_gross_exposure"
    return None

# --------------------------------------------------------------------------
# Simulated execution (paper only)
# --------------------------------------------------------------------------

FEE_BPS = 10.0  # 10 bps illustrative taker fee

def paper_fill(symbol: str, side: str, qty: float, price: float) -> Dict:
    """Simulated fill. Never presented as an exchange fill."""
    if qty <= 0 or price <= 0:
        raise ValueError("invalid fill args")
    notional = qty * price
    fee = notional * FEE_BPS / 10_000.0
    pos = state.positions.setdefault(symbol, Position(mark=price))

    if side == "buy":
        new_qty = pos.qty + qty
        pos.avg_price = ((pos.qty * pos.avg_price) + notional) / new_qty if new_qty else 0.0
        pos.qty = new_qty
        state.cash -= notional + fee
    elif side == "sell":
        sell_qty = min(qty, pos.qty)
        if sell_qty <= 0:
            raise ValueError("no position to sell")
        realized = (price - pos.avg_price) * sell_qty
        state.cash += sell_qty * price - fee
        pos.qty -= sell_qty
        if pos.qty <= 1e-12:
            pos.qty = 0.0
            pos.avg_price = 0.0
        audit("paper_fill", symbol=symbol, side="sell", qty=sell_qty,
              price=price, fee=fee, realized=realized)
    else:
        raise ValueError("side must be buy or sell")

    if side == "buy":
        audit("paper_fill", symbol=symbol, side="buy", qty=qty, price=price, fee=fee)

    return {"symbol": symbol, "side": side, "qty": qty, "price": price,
            "fee": fee, "notional": notional, "simulated": True, "venue": "PAPER_SIMULATED"}

# --------------------------------------------------------------------------
# Strategy engine (deliberately simple, honest about being illustrative)
# --------------------------------------------------------------------------

def sma(xs: List[float], n: int) -> Optional[float]:
    if len(xs) < n:
        return None
    return sum(xs[-n:]) / n

def signal_for(symbol: str) -> Optional[str]:
    """Momentum crossover on the last-price series. Returns 'buy'/'sell'/None."""
    xs = list(state.prices[symbol])
    fast = sma(xs, 5)
    slow = sma(xs, 20)
    if fast is None or slow is None:
        return None
    pos = state.positions.get(symbol, Position())
    if fast > slow and pos.qty == 0:
        return "buy"
    if fast < slow and pos.qty > 0:
        return "sell"
    return None

# --------------------------------------------------------------------------
# Market data ingestion (Kraken PUBLIC Spot, no keys)
# --------------------------------------------------------------------------

async def fetch_ticker(client: httpx.AsyncClient) -> Optional[Dict]:
    try:
        r = await client.get(KRAKEN_TICKER, params={"pair": ",".join(SYMBOLS)}, timeout=10.0)
        r.raise_for_status()
        payload = r.json()
    except Exception as exc:  # noqa: BLE001
        state.last_poll_error = repr(exc)
        audit("tick_error", error=repr(exc))
        return None
    if payload.get("error"):
        state.last_poll_error = str(payload["error"])
        audit("tick_error", error=payload["error"])
        return None
    state.last_poll_error = None
    return payload.get("result", {})

def map_pair(result_key: str) -> Optional[str]:
    # Kraken occasionally returns alt keys; match against configured symbols loosely.
    for s in SYMBOLS:
        if result_key == s:
            return s
    # crude fallback: strip to alpha and compare prefix
    for s in SYMBOLS:
        if result_key.startswith(s[:3]) or s.startswith(result_key[:3]):
            return s
    return None

async def market_loop(app: FastAPI) -> None:
    async with httpx.AsyncClient() as client:
        while True:
            result = await fetch_ticker(client)
            if result:
                for key, info in result.items():
                    sym = map_pair(key) or key
                    try:
                        last = float(info["c"][0])
                    except (KeyError, IndexError, ValueError):
                        continue
                    state.last_price[sym] = last
                    state.prices.setdefault(sym, deque(maxlen=200)).append(last)
                    state.positions.setdefault(sym, Position(mark=last)).mark = last
                    # strategy tick
                    sig = signal_for(sym)
                    if sig:
                        price = last
                        eq = total_equity()
                        if sig == "buy":
                            target_notional = min(eq * MAX_POS_PCT * 0.25, eq * 0.10)
                            qty = target_notional / price if price else 0
                            reason = risk_check(sym, "buy", target_notional)
                            if reason:
                                audit("signal_blocked", symbol=sym, side="buy", reason=reason)
                            else:
                                paper_fill(sym, "buy", qty, price)
                                audit("signal_executed", symbol=sym, side="buy", qty=qty, price=price)
                        elif sig == "sell":
                            pos = state.positions.get(sym)
                            if pos and pos.qty > 0:
                                paper_fill(sym, "sell", pos.qty, price)
                                audit("signal_executed", symbol=sym, side="sell", qty=pos.qty, price=price)
                state.last_tick_at = time.time()
                eq = total_equity()
                state.equity_curve.append({"ts": time.time(), "equity": eq})
                # daily roll
                today = time.strftime("%Y-%m-%d")
                if today != state.day:
                    state.day = today
                    state.day_start_equity = eq
                    audit("day_roll", day=today, day_start_equity=eq)
                # auto-halt check
                if not state.kill_switch and (eq - state.day_start_equity) / state.day_start_equity <= -DAILY_LOSS_HALT:
                    state.kill_switch = True
                    state.kill_reason = "daily_loss_halt"
                    audit("kill_switch", reason="daily_loss_halt", equity=eq)
            await asyncio.sleep(POLL_SECONDS)

# --------------------------------------------------------------------------
# FastAPI app
# --------------------------------------------------------------------------

app = FastAPI(title="TA-1 AEGIS-7", version="0.7.0-public-paper")
app.mount("/static", StaticFiles(directory="static"), name="static")

@app.on_event("startup")
async def _startup() -> None:
    try:
        verify_and_restore_ledger()
    except Exception as exc:
        global LEDGER_OK
        LEDGER_OK = False
        state.kill_switch = True
        state.kill_reason = "audit_integrity_failure"
        state.last_poll_error = f"audit ledger verification failed: {exc}"
    audit("startup", symbols=SYMBOLS, equity0=EQUITY0,
          max_gross=MAX_GROSS, max_pos_pct=MAX_POS_PCT,
          daily_loss_halt=DAILY_LOSS_HALT, enable_uat=False)
    app.state.market_task = asyncio.create_task(market_loop(app))

@app.on_event("shutdown")
async def _shutdown() -> None:
    task = getattr(app.state, "market_task", None)
    if task:
        task.cancel()
    audit("shutdown")

@app.get("/health")
async def health() -> Dict:
    age = None if state.last_tick_at is None else round(time.time() - state.last_tick_at, 3)
    return {
        "status": "ok" if state.last_tick_at else "warming_up",
        "mode": state.mode,
        "uptime_s": round(time.time() - state.started_at, 1),
        "last_tick_age_s": age,
        "last_poll_error": state.last_poll_error,
        "kill_switch": state.kill_switch,
        "kill_reason": state.kill_reason,
        "symbols": SYMBOLS,
    }

@app.get("/api/state")
async def get_state() -> Dict:
    eq = total_equity()
    return {
        "mode": state.mode,
        "equity": eq,
        "cash": state.cash,
        "gross_exposure_ratio": gross_exposure_ratio(),
        "kill_switch": state.kill_switch,
        "kill_reason": state.kill_reason,
        "day_start_equity": state.day_start_equity,
        "positions": {
            s: {
                "qty": p.qty,
                "avg_price": p.avg_price,
                "mark": p.mark,
                "market_value": p.market_value(),
                "unrealized": p.unrealized(),
            }
            for s, p in state.positions.items()
        },
        "last_price": state.last_price,
        "seq": state.seq,
    }

@app.get("/api/cvar")
async def get_cvar() -> Dict:
    return {
        "mode": state.mode,
        "cvar_95_by_symbol_est": {
            s: cvar_ests(state.prices.get(s, deque()))
            for s in SYMBOLS
        },
        "note": "Historical-simulation CVaR estimate on public mid prices; illustrative only.",
    }

@app.post("/api/kill")
async def kill() -> Dict:
    raise HTTPException(403, "Public deployment is read-only; operator controls are disabled.")


@app.post("/api/resume")
async def resume() -> Dict:
    raise HTTPException(403, "Public deployment is read-only; operator controls are disabled.")


@app.get("/api/audit/tail")
async def audit_tail(n: int = 100) -> JSONResponse:
    n = max(1, min(n, 200))
    try:
        with open(AUDIT_PATH, "r", encoding="utf-8") as fh:
            lines = fh.readlines()[-n:]
    except FileNotFoundError:
        lines = []
    return JSONResponse({"mode": state.mode, "records": [json.loads(l) for l in lines]})

@app.post("/api/exec")
async def exec_order() -> Dict:
    raise HTTPException(403, "Public deployment is read-only; simulated manual execution is disabled.")


@app.get("/api/mode")
async def get_mode() -> Dict:
    return {"mode": "PAPER_SIMULATED", "simulated": True, "venue": "PAPER_SIMULATED", "read_only": True}



@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
    return response

@app.get("/")
async def root():
    return FileResponse("static/index.html")


@app.get("/api/info")
async def info() -> Dict:
    return {
        "service": "TA-1 AEGIS-7",
        "mode": state.mode,
        "endpoints": ["/health", "/api/mode", "/api/state", "/api/cvar", "/api/audit/tail"],
        "public_read_only": True,
        "disclaimer": ("PAPER_SIMULATED: all fills are simulated by this process. "
                       "Not connected to a Kraken exchange account, UAT, or real money."),
    }
