"""Public, read-only WSGI adapter for the TA-1 AEGIS-7 paper demo.

The hosted process exposes public Kraken Spot observations and audit status.
It does not run the research engine, maintain a simulated portfolio, or submit
orders. Audit records use the v0.5.2 engine's existing JSONL hash-chain API.
"""
from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from http import HTTPStatus
from pathlib import Path
from typing import Any, Callable
from wsgiref.simple_server import make_server

from ta1 import __version__
from ta1.audit import AuditChainError, AuditLog, GENESIS

PAIRS = ("XBTUSD", "ETHUSD", "SOLUSD")
_market_cache: dict[str, Any] = {"at": 0.0, "data": None, "error": None}
_STATIC_DIR = Path(__file__).resolve().parent / "static"


def snapshot() -> tuple[dict[str, Any] | None, str | None]:
    """Return cached Kraken public Spot ticker data, without account access."""
    now = time.time()
    if _market_cache["data"] is not None and now - _market_cache["at"] < 10:
        return _market_cache["data"], _market_cache["error"]
    try:
        query = urllib.parse.urlencode({"pair": ",".join(PAIRS)})
        request = urllib.request.Request(
            "https://api.kraken.com/0/public/Ticker?" + query,
            headers={"User-Agent": "TA-1-AEGIS-7-public-paper-demo/0.5.2"},
        )
        with urllib.request.urlopen(request, timeout=8) as response:
            body = json.loads(response.read().decode("utf-8"))
        if body.get("error"):
            raise RuntimeError(", ".join(body["error"]))
        rows = []
        for pair, item in body["result"].items():
            bid = float(item["b"][0])
            ask = float(item["a"][0])
            last = float(item["c"][0])
            rows.append({
                "pair": pair,
                "bid": bid,
                "ask": ask,
                "last": last,
                "volume24h": float(item["v"][1]),
                "spreadPct": ((ask - bid) / last * 100) if last else None,
            })
        data = {
            "source": "Kraken Spot public REST API",
            "observedAt": datetime.now(timezone.utc).isoformat(),
            "pairs": rows,
        }
        _market_cache.update(at=now, data=data, error=None)
        return data, None
    except Exception as exc:  # public feed failure must not break health/audit
        message = f"{type(exc).__name__}: {exc}"
        if _market_cache["data"] is not None:
            return _market_cache["data"], "Refresh failed; showing last successful snapshot. " + message
        return None, message


class PublicPaperWSGI:
    """Small WSGI app with a fail-closed audit integrity check per request."""

    blocked_paths = {"/api/exec", "/api/kill", "/api/resume"}
    static_types = {
        "app.js": "application/javascript; charset=utf-8",
        "style.css": "text/css; charset=utf-8",
    }

    def __init__(
        self,
        audit_path: str | Path,
        cvar_path: str | Path,
        market_snapshot: Callable[[], tuple[dict[str, Any] | None, str | None]],
    ) -> None:
        self.audit_path = Path(audit_path)
        self.cvar_path = Path(cvar_path)
        self.market_snapshot = market_snapshot
        self.audit: AuditLog | None = None
        self.audit_error: str | None = None
        try:
            self.audit = AuditLog(self.audit_path, verify_existing=True)
            self.audit.append({
                "run_id": "render-public-" + uuid.uuid4().hex,
                "step": 0,
                "action": "service_start",
                "mode": "PAPER_SIMULATED",
                "engine_version": __version__,
                "strategy_running": False,
                "orders_enabled": False,
            })
            valid, errors = self.audit.verify()
            if not valid:
                raise AuditChainError("new service-start record failed verification: " + "; ".join(errors[:5]))
        except (AuditChainError, OSError, ValueError) as exc:
            self.audit = None
            self.audit_error = f"{type(exc).__name__}: {exc}"

    def _audit_status(self) -> tuple[bool, list[dict[str, Any]], list[str]]:
        if self.audit is None:
            return False, [], [self.audit_error or "audit initialization failed"]
        try:
            valid, errors = self.audit.verify()
            if not valid:
                return False, [], errors
            rows = self.audit.records()
            return True, rows, []
        except (AuditChainError, OSError, ValueError) as exc:
            return False, [], [f"{type(exc).__name__}: {exc}"]

    @staticmethod
    def _json_bytes(payload: Any) -> bytes:
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")

    @staticmethod
    def _security_headers(content_type: str, body_length: int, extra: list[tuple[str, str]] | None = None) -> list[tuple[str, str]]:
        headers = [
            ("Content-Type", content_type),
            ("Content-Length", str(body_length)),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
            ("X-Frame-Options", "DENY"),
            ("Referrer-Policy", "no-referrer"),
            ("Permissions-Policy", "camera=(), microphone=(), geolocation=()"),
            ("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"),
        ]
        if extra:
            headers.extend(extra)
        return headers

    def _respond(
        self,
        start_response: Callable[..., Any],
        code: int,
        payload: Any,
        method: str,
        content_type: str = "application/json; charset=utf-8",
        extra_headers: list[tuple[str, str]] | None = None,
    ) -> list[bytes]:
        body = payload if isinstance(payload, bytes) else self._json_bytes(payload)
        status = HTTPStatus(code)
        start_response(
            f"{status.value} {status.phrase}",
            self._security_headers(content_type, len(body), extra_headers),
        )
        return [] if method == "HEAD" else [body]

    def _cvar(self) -> dict[str, Any]:
        if not self.cvar_path.is_file():
            return {
                "status": "unavailable",
                "source": "TA-1 v0.5.1 public Kraken measurement module",
                "reason": "No collected Kraken OHLC dataset has been analyzed in this deployment.",
                "assets": {},
            }
        try:
            measured = json.loads(self.cvar_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {
                "status": "unavailable",
                "source": "TA-1 v0.5.1 public Kraken measurement module",
                "reason": "The configured measurement file could not be read as JSON.",
                "assets": {},
            }
        source_assets = measured.get("assets") if isinstance(measured, dict) else None
        if not isinstance(source_assets, dict) or not source_assets:
            return {
                "status": "unavailable",
                "source": "TA-1 v0.5.1 public Kraken measurement module",
                "reason": "The measurement file contains no asset observations.",
                "assets": {},
            }
        fields = (
            "interval", "bars", "annualized_volatility", "historical_var_95_log_loss",
            "historical_expected_shortfall_95_log_loss", "max_drawdown_close_to_close",
        )
        assets = {
            str(name): {key: value.get(key) for key in fields if key in value}
            for name, value in source_assets.items()
            if isinstance(value, dict)
        }
        if not assets:
            return {
                "status": "unavailable",
                "source": "TA-1 v0.5.1 public Kraken measurement module",
                "reason": "The measurement file contains no recognized asset summaries.",
                "assets": {},
            }
        return {
            "status": "available",
            "source": measured.get("source", "Kraken public Spot OHLC"),
            "generated_at_utc": measured.get("generated_at_utc"),
            "interpretation": "Descriptive historical diagnostics, not a forecast or strategy backtest.",
            "assets": assets,
        }

    def __call__(self, environ: dict[str, Any], start_response: Callable[..., Any]) -> list[bytes]:
        method = str(environ.get("REQUEST_METHOD", "GET")).upper()
        path = str(environ.get("PATH_INFO", "/")).rstrip("/") or "/"

        if method not in {"GET", "HEAD"}:
            return self._respond(start_response, 403, {"error": "public interface is read-only"}, method,
                                 extra_headers=[("Allow", "GET, HEAD")])
        if path in self.blocked_paths:
            return self._respond(start_response, 403, {"error": "public execution and control routes are disabled"}, method)

        audit_ok, records, audit_errors = self._audit_status()
        if not audit_ok:
            return self._respond(start_response, 503, {
                "status": "degraded",
                "error": "audit integrity verification failed",
                "audit_errors": audit_errors[:5],
            }, method)

        if path == "/":
            try:
                body = (_STATIC_DIR / "index.html").read_bytes()
            except OSError:
                return self._respond(start_response, 503, {"error": "dashboard assets unavailable"}, method)
            return self._respond(start_response, 200, body, method, "text/html; charset=utf-8")

        if path.startswith("/static/"):
            name = path.removeprefix("/static/")
            content_type = self.static_types.get(name)
            if content_type is None:
                return self._respond(start_response, 404, {"error": "not found"}, method)
            try:
                body = (_STATIC_DIR / name).read_bytes()
            except OSError:
                return self._respond(start_response, 503, {"error": "dashboard assets unavailable"}, method)
            return self._respond(start_response, 200, body, method, content_type)

        if path == "/health":
            head_hash = records[-1].get("hash", GENESIS) if records else GENESIS
            return self._respond(start_response, 200, {
                "status": "ok",
                "mode": "PAPER_SIMULATED",
                "strategy_running": False,
                "orders_enabled": False,
                "audit": {"ok": True, "records": len(records), "head_hash": head_hash},
            }, method)

        if path == "/api/mode":
            return self._respond(start_response, 200, {
                "mode": "PAPER_SIMULATED",
                "public": True,
                "read_only": True,
                "strategy_running": False,
                "orders_enabled": False,
                "account_credentials_configured": False,
            }, method)

        if path == "/api/state":
            try:
                market, feed_error = self.market_snapshot()
            except Exception as exc:
                market, feed_error = None, f"{type(exc).__name__}: {exc}"
            if market is not None:
                market = dict(market)
                if feed_error:
                    market["warning"] = feed_error
            return self._respond(start_response, 200, {
                "mode": "PAPER_SIMULATED",
                "strategy": {"status": "not_running", "reason": "The hosted web layer is a read-only viewer."},
                "execution": {"orders_enabled": False, "account_credentials_configured": False},
                "portfolio": {"status": "not_running", "equity": None, "positions": []},
                "market_feed": {
                    "status": "unavailable" if market is None else ("stale" if feed_error else "ok"),
                    "error": feed_error if market is None else None,
                },
                "market": market,
            }, method)

        if path == "/api/cvar":
            return self._respond(start_response, 200, self._cvar(), method)

        if path == "/api/audit/tail":
            query = urllib.parse.parse_qs(str(environ.get("QUERY_STRING", "")))
            try:
                limit = int(query.get("limit", ["100"])[0])
            except (TypeError, ValueError):
                return self._respond(start_response, 400, {"error": "limit must be an integer from 1 to 500"}, method)
            if not 1 <= limit <= 500:
                return self._respond(start_response, 400, {"error": "limit must be an integer from 1 to 500"}, method)
            tail = records[-limit:]
            head_hash = records[-1].get("hash", GENESIS) if records else GENESIS
            return self._respond(start_response, 200, {
                "ok": True,
                "format": "ta1.audit v0.5.2 SHA-256 JSONL chain",
                "count": len(records),
                "head_hash": head_hash,
                "records": tail,
            }, method)

        return self._respond(start_response, 404, {"error": "not found"}, method)


def create_app(
    audit_path: str | Path | None = None,
    cvar_path: str | Path | None = None,
    market_snapshot: Callable[[], tuple[dict[str, Any] | None, str | None]] = snapshot,
) -> PublicPaperWSGI:
    """Create the app; optional paths and market function keep tests offline."""
    default_audit = os.environ.get("AEGIS7_AUDIT_PATH", "audit/audit.jsonl")
    default_cvar = os.environ.get(
        "AEGIS7_CVAR_PATH",
        str(Path(__file__).resolve().parent / "data" / "kraken_public" / "measurements.json"),
    )
    return PublicPaperWSGI(
        audit_path if audit_path is not None else default_audit,
        cvar_path if cvar_path is not None else default_cvar,
        market_snapshot,
    )


app = create_app()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "10000"))
    make_server("0.0.0.0", port, app).serve_forever()
