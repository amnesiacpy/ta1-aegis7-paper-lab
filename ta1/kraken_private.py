"""Kraken Spot private REST support: authenticated reads and validate-only order checks.

No live order submission, cancellation, withdrawal, or key discovery is exposed here.
Credentials are supplied by the caller's environment/secret manager and never logged.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import threading
import time
import urllib.parse
import urllib.request
from typing import Any, Callable, Mapping


SPOT_BASE = "https://api.kraken.com"
READ_ENDPOINTS = {
    "Balance", "TradeBalance", "OpenOrders", "ClosedOrders",
    "QueryOrders", "TradesHistory", "QueryTrades",
}
class KrakenAuthError(RuntimeError): pass
class LiveTradingDisabled(PermissionError): pass


class MonotonicNonce:
    """Thread-safe millisecond nonce; strictly increasing within this process."""
    def __init__(self, clock_ms: Callable[[], int] | None = None):
        self._clock = clock_ms or (lambda: time.time_ns() // 1_000_000)
        self._last = 0
        self._lock = threading.Lock()

    def next(self) -> str:
        with self._lock:
            self._last = max(int(self._clock()), self._last + 1)
            return str(self._last)


def spot_api_sign(uri_path: str, post_data: str, nonce: str, secret_b64: str) -> str:
    """Kraken Spot API-Sign: b64(HMAC-SHA512(b64decode(secret), path + SHA256(nonce+postdata)))."""
    try:
        secret = base64.b64decode(secret_b64, validate=True)
    except Exception as exc:
        raise KrakenAuthError("API secret is not valid base64") from exc
    digest = hashlib.sha256((nonce + post_data).encode("utf-8")).digest()
    mac = hmac.new(secret, uri_path.encode("utf-8") + digest, hashlib.sha512).digest()
    return base64.b64encode(mac).decode("ascii")


def _form_value(value: Any) -> Any:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return ",".join(str(x) for x in value)
    return str(value)


class KrakenSpotPrivateReadClient:
    """Least-capability Spot private client. Read methods + AddOrder(validate=true) only."""
    def __init__(self, api_key: str | None = None, api_secret: str | None = None, *,
                 timeout: float = 8.0, transport=None, nonce: MonotonicNonce | None = None):
        self.api_key = api_key if api_key is not None else os.getenv("KRAKEN_SPOT_API_KEY", "")
        self.api_secret = api_secret if api_secret is not None else os.getenv("KRAKEN_SPOT_API_SECRET", "")
        if not self.api_key or not self.api_secret:
            raise KrakenAuthError("set KRAKEN_SPOT_API_KEY and KRAKEN_SPOT_API_SECRET in a secret manager")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.timeout = timeout
        self.transport = transport or urllib.request.urlopen
        self.nonce = nonce or MonotonicNonce()

    def _post(self, endpoint: str, params: Mapping[str, Any] | None = None) -> dict[str, Any]:
        if endpoint not in READ_ENDPOINTS and endpoint != "AddOrder":
            raise ValueError("endpoint is not on the private read/validate allowlist")
        data = {k: _form_value(v) for k, v in (params or {}).items()}
        nonce = self.nonce.next()
        data["nonce"] = nonce
        if endpoint == "AddOrder":
            if str(data.get("validate", "")).lower() != "true":
                raise LiveTradingDisabled("AddOrder is allowed only with validate=true")
        body = urllib.parse.urlencode(data)
        path = f"/0/private/{endpoint}"
        signature = spot_api_sign(path, body, nonce, self.api_secret)
        req = urllib.request.Request(
            SPOT_BASE + path, data=body.encode("utf-8"), method="POST",
            headers={"API-Key": self.api_key, "API-Sign": signature,
                     "Content-Type": "application/x-www-form-urlencoded",
                     "User-Agent": "TA-1-AEGIS-7/0.5.2"},
        )
        try:
            response = self.transport(req, timeout=self.timeout)
            raw = response.read() if hasattr(response, "read") else response
            payload = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
        except Exception as exc:
            # Never retry private writes automatically; even reads are surfaced as uncertain.
            raise KrakenAuthError(f"Kraken private request failed: {type(exc).__name__}") from exc
        if payload.get("error"):
            raise KrakenAuthError("Kraken private API returned an error: " + "; ".join(payload["error"]))
        return payload.get("result", {})

    def balance(self): return self._post("Balance")
    def trade_balance(self): return self._post("TradeBalance")
    def open_orders(self): return self._post("OpenOrders", {"trades": True})
    def closed_orders(self, **filters): return self._post("ClosedOrders", filters)
    def query_orders(self, txid: str): return self._post("QueryOrders", {"txid": txid, "trades": True})
    def trades_history(self, **filters): return self._post("TradesHistory", filters)
    def query_trades(self, txid: str): return self._post("QueryTrades", {"txid": txid})
    def validate_order(self, *, pair: str, side: str, ordertype: str, volume: str,
                       price: str | None = None, **extra):
        if side not in {"buy", "sell"}:
            raise ValueError("side must be buy or sell")
        params = {"pair": pair, "type": side, "ordertype": ordertype,
                  "volume": volume, "validate": True, **extra}
        if price is not None:
            params["price"] = price
        return self._post("AddOrder", params)

    def submit_order(self, *_args, **_kwargs):
        raise LiveTradingDisabled("live order submission is not implemented or enabled in this release")
    def cancel_order(self, *_args, **_kwargs):
        raise LiveTradingDisabled("live cancellation is not implemented or enabled in this release")
    def amend_order(self, *_args, **_kwargs):
        raise LiveTradingDisabled("live amendment is not implemented or enabled in this release")
