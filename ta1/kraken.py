"""Kraken endpoint registry and read-only public market-data client.

Private/authenticated order submission is intentionally not implemented in this
release. This is an integration boundary, not a live-trading adapter.
"""
from __future__ import annotations
import json
import urllib.parse
import urllib.request
from dataclasses import dataclass

SPOT_REST = "https://api.kraken.com/0"
SPOT_WS = "wss://ws.kraken.com/v2"
FUTURES_REST = "https://futures.kraken.com/derivatives/api/v3"
FUTURES_HISTORY = "https://futures.kraken.com/api/history/v2"
FUTURES_CHARTS = "https://futures.kraken.com/api/charts/v1"
FUTURES_WS = "wss://futures.kraken.com/ws/v1"

class LiveTradingDisabled(PermissionError):
    pass

@dataclass(frozen=True)
class KrakenMarketSnapshot:
    pair: str
    bid: float
    ask: float
    last: float
    volume_24h: float | None = None

class KrakenPublicClient:
    """Minimal unauthenticated Spot public REST client; no credentials accepted."""
    def __init__(self, timeout: float = 5.0):
        if timeout <= 0: raise ValueError("timeout must be positive")
        self.timeout = timeout

    def _get(self, path: str, params: dict[str, str]) -> dict:
        query = urllib.parse.urlencode(params)
        req = urllib.request.Request(f"{SPOT_REST}/{path}?{query}", headers={"User-Agent":"TA-1-AEGIS-7/0.5.0"})
        with urllib.request.urlopen(req, timeout=self.timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        if payload.get("error"):
            raise RuntimeError("Kraken public API error: " + ",".join(payload["error"]))
        return payload["result"]

    def ticker(self, pair: str) -> KrakenMarketSnapshot:
        if not pair or len(pair) > 32: raise ValueError("invalid pair")
        result = self._get("Ticker", {"pair": pair})
        if not result: raise RuntimeError("empty ticker response")
        key, item = next(iter(result.items()))
        return KrakenMarketSnapshot(key, float(item["b"][0]), float(item["a"][0]),
                                     float(item["c"][0]), float(item["v"][1]))

class KrakenOrderGateway:
    """Fail-closed placeholder; no private endpoints or order POSTs exist."""
    def __init__(self, *, venue: str, enabled: bool = False):
        if venue not in {"spot", "futures"}: raise ValueError("venue must be spot or futures")
        self.venue, self.enabled = venue, bool(enabled)

    def submit_order(self, *_args, **_kwargs):
        raise LiveTradingDisabled(
            "Kraken live order submission is disabled: venue contract, auth, order lifecycle, "
            "reconciliation, and human authorization gates are not validated."
        )
