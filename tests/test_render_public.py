from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path
from typing import Any
from wsgiref.util import setup_testing_defaults

from verifier import verify_file
from webapp import create_app


def request(app: Any, path: str, method: str = "GET", query: str = "") -> tuple[str, dict[str, str], bytes]:
    environ: dict[str, Any] = {}
    setup_testing_defaults(environ)
    environ["REQUEST_METHOD"] = method
    environ["PATH_INFO"] = path
    environ["QUERY_STRING"] = query
    environ["wsgi.input"] = BytesIO(b"")
    captured: dict[str, Any] = {}

    def start_response(status: str, headers: list[tuple[str, str]], exc_info: Any = None) -> None:
        captured["status"] = status
        captured["headers"] = dict(headers)

    body = b"".join(app(environ, start_response))
    return captured["status"], captured["headers"], body


def fake_market() -> tuple[dict[str, Any], None]:
    return {
        "source": "offline test fixture",
        "observedAt": "2026-12-27T00:00:00+00:00",
        "pairs": [{"pair": "XBTUSD", "bid": 1.0, "ask": 1.1, "last": 1.05, "volume24h": 10.0, "spreadPct": 9.52}],
    }, None


def test_read_only_api_endpoints_return_200(tmp_path: Path) -> None:
    app = create_app(audit_path=tmp_path / "audit.jsonl", cvar_path=tmp_path / "missing-measurements.json", market_snapshot=fake_market)

    health_status, _, health_body = request(app, "/health")
    mode_status, _, mode_body = request(app, "/api/mode")
    state_status, _, state_body = request(app, "/api/state")
    cvar_status, _, cvar_body = request(app, "/api/cvar")
    tail_status, _, tail_body = request(app, "/api/audit/tail")

    assert [health_status, mode_status, state_status, cvar_status, tail_status] == [
        "200 OK", "200 OK", "200 OK", "200 OK", "200 OK"
    ]
    assert json.loads(health_body)["status"] == "ok"
    assert json.loads(mode_body)["mode"] == "PAPER_SIMULATED"
    state = json.loads(state_body)
    assert state["strategy"]["status"] == "not_running"
    assert state["portfolio"]["positions"] == []
    assert state["market"]["pairs"][0]["pair"] == "XBTUSD"
    assert json.loads(cvar_body)["status"] == "unavailable"
    tail = json.loads(tail_body)
    assert tail["ok"] is True
    assert tail["count"] == 1
    assert tail["records"][0]["action"] == "service_start"


def test_execution_and_control_routes_are_forbidden(tmp_path: Path) -> None:
    app = create_app(audit_path=tmp_path / "audit.jsonl", market_snapshot=fake_market)
    for path in ("/api/exec", "/api/kill", "/api/resume"):
        status, _, _ = request(app, path, "GET")
        assert status == "403 Forbidden"


def test_all_non_get_and_head_methods_are_forbidden(tmp_path: Path) -> None:
    app = create_app(audit_path=tmp_path / "audit.jsonl", market_snapshot=fake_market)
    for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
        status, _, _ = request(app, "/api/state", method)
        assert status == "403 Forbidden"


def test_head_is_allowed_without_response_body(tmp_path: Path) -> None:
    app = create_app(audit_path=tmp_path / "audit.jsonl", market_snapshot=fake_market)
    status, headers, body = request(app, "/health", "HEAD")
    assert status == "200 OK"
    assert headers["Content-Length"] != "0"
    assert body == b""


def test_tampered_audit_chain_fails_closed(tmp_path: Path) -> None:
    ledger = tmp_path / "audit.jsonl"
    app = create_app(audit_path=ledger, market_snapshot=fake_market)
    original = ledger.read_text(encoding="utf-8")
    ledger.write_text(original.replace('"action":"service_start"', '"action":"service_broken"', 1), encoding="utf-8")

    status, _, body = request(app, "/health")
    assert status == "503 Service Unavailable"
    assert json.loads(body)["error"] == "audit integrity verification failed"
    verify_code, report = verify_file(ledger)
    assert verify_code == 1
    assert report["ok"] is False


def test_standalone_verifier_accepts_fresh_core_ledger(tmp_path: Path) -> None:
    ledger = tmp_path / "audit.jsonl"
    create_app(audit_path=ledger, market_snapshot=fake_market)
    code, report = verify_file(ledger)
    assert code == 0
    assert report["ok"] is True
    assert report["rows"] == 1


def test_cvar_reads_v051_measurement_output_without_relabeling_it(tmp_path: Path) -> None:
    measurements = tmp_path / "measurements.json"
    measurements.write_text(json.dumps({
        "generated_at_utc": "2026-12-27T00:00:00+00:00",
        "source": "Kraken public Spot OHLC",
        "status": "DESCRIPTIVE_NOT_A_STRATEGY_BACKTEST",
        "assets": {
            "btc_1d": {
                "bars": 719,
                "historical_var_95_log_loss": 0.03,
                "historical_expected_shortfall_95_log_loss": 0.05,
            }
        },
    }), encoding="utf-8")
    app = create_app(audit_path=tmp_path / "audit.jsonl", cvar_path=measurements, market_snapshot=fake_market)

    status, _, body = request(app, "/api/cvar")
    payload = json.loads(body)
    assert status == "200 OK"
    assert payload["status"] == "available"
    assert payload["interpretation"].startswith("Descriptive historical")
    assert payload["assets"]["btc_1d"]["historical_expected_shortfall_95_log_loss"] == 0.05


def test_dashboard_assets_have_restrictive_security_headers(tmp_path: Path) -> None:
    app = create_app(audit_path=tmp_path / "audit.jsonl", market_snapshot=fake_market)
    status, headers, body = request(app, "/")
    assert status == "200 OK"
    assert b"/static/app.js" in body
    assert "script-src 'self'" in headers["Content-Security-Policy"]
    assert headers["X-Content-Type-Options"] == "nosniff"


def test_audit_tail_limit_is_bounded(tmp_path: Path) -> None:
    app = create_app(audit_path=tmp_path / "audit.jsonl", market_snapshot=fake_market)
    status, _, body = request(app, "/api/audit/tail", query="limit=501")
    assert status == "400 Bad Request"
    assert "1 to 500" in json.loads(body)["error"]
