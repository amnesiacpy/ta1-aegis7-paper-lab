"""Kraken Futures REST signing helpers and demo-only private-read boundary.

This module does not expose order placement, cancellation, or withdrawals.
Use the official demo environment for contract testing; production is rejected.
"""
from __future__ import annotations
import base64
import hashlib
import hmac
import os
import urllib.parse
from dataclasses import dataclass


FUTURES_PRODUCTION = "https://futures.kraken.com/derivatives/api/v3"
FUTURES_DEMO = "https://demo-futures.kraken.com/derivatives/api/v3"


class FuturesAuthError(RuntimeError): pass


def futures_authent(post_data_encoded: str, nonce: str, endpoint_path: str, secret_b64: str) -> str:
    """Current Futures v3 Authent: b64(HMAC-SHA512(b64secret, SHA256(postData+nonce+path)))."""
    try:
        secret = base64.b64decode(secret_b64, validate=True)
    except Exception as exc:
        raise FuturesAuthError("Futures API secret is not valid base64") from exc
    msg = (post_data_encoded + nonce + endpoint_path).encode("utf-8")
    digest = hashlib.sha256(msg).digest()
    return base64.b64encode(hmac.new(secret, digest, hashlib.sha512).digest()).decode("ascii")


@dataclass(frozen=True)
class FuturesEnvironment:
    name: str
    base_url: str

    @classmethod
    def demo(cls):
        return cls("demo", FUTURES_DEMO)

    @classmethod
    def production(cls):
        return cls("production", FUTURES_PRODUCTION)


def require_futures_demo(environment: FuturesEnvironment) -> None:
    if environment.name != "demo" or environment.base_url != FUTURES_DEMO:
        raise PermissionError("Futures contract tests are restricted to Kraken demo environment")


class KrakenFuturesDemoReadClient:
    """Authenticated read-only Futures client restricted to demo-futures.kraken.com."""
    READ_PATHS = {"accounts", "openorders", "openpositions"}

    def __init__(self, api_key: str | None = None, api_secret: str | None = None, *,
                 environment: FuturesEnvironment | None = None, timeout: float = 8.0,
                 transport=None, nonce_factory=None):
        import os, urllib.request
        from .kraken_private import MonotonicNonce
        self.api_key = api_key if api_key is not None else os.getenv("KRAKEN_FUTURES_DEMO_API_KEY", "")
        self.api_secret = api_secret if api_secret is not None else os.getenv("KRAKEN_FUTURES_DEMO_API_SECRET", "")
        if not self.api_key or not self.api_secret:
            raise FuturesAuthError("demo API credentials must be supplied via a secret manager")
        self.environment = environment or FuturesEnvironment.demo()
        require_futures_demo(self.environment)
        if timeout <= 0: raise ValueError("timeout must be positive")
        self.timeout = timeout
        self.transport = transport or urllib.request.urlopen
        self._nonce_factory = nonce_factory or MonotonicNonce().next

    def _get(self, path: str, params: dict | None = None):
        import json, urllib.parse, urllib.request
        if path not in self.READ_PATHS:
            raise ValueError("Futures endpoint is not on read-only allowlist")
        query = urllib.parse.urlencode(params or {})
        nonce = self._nonce_factory()
        endpoint_path = "/api/v3/" + path
        authent = futures_authent(query, nonce, endpoint_path, self.api_secret)
        url = self.environment.base_url + "/" + path + (("?" + query) if query else "")
        req = urllib.request.Request(url, method="GET", headers={
            "APIKey": self.api_key, "Authent": authent, "Nonce": nonce,
            "Accept": "application/json", "User-Agent": "TA-1-AEGIS-7/0.5.2",
        })
        try:
            response = self.transport(req, timeout=self.timeout)
            raw = response.read() if hasattr(response, "read") else response
            payload = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
        except Exception as exc:
            raise FuturesAuthError(f"Futures demo request failed: {type(exc).__name__}") from exc
        if payload.get("result") not in (None, "success"):
            raise FuturesAuthError("Futures demo API returned a non-success result")
        return payload

    def accounts(self): return self._get("accounts")
    def open_orders(self): return self._get("openorders")
    def open_positions(self): return self._get("openpositions")

    def submit_order(self, *_args, **_kwargs):
        raise PermissionError("Futures order submission is not implemented in this release")
    def cancel_order(self, *_args, **_kwargs):
        raise PermissionError("Futures cancellation is not implemented in this release")
