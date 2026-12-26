"""Operator alert transport: POST JSON + HMAC-SHA256 in X-Signature."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Optional


class OperatorNotifier:
    def __init__(self, cfg, *, transport: Optional[Callable[[urllib.request.Request, float], Any]] = None,
                 env: Optional[dict[str, str]] = None):
        self.cfg = cfg
        self.env = env if env is not None else os.environ
        self.endpoint = self.env.get(cfg.operator_endpoint_env, "").strip()
        self.hmac_key = self.env.get(cfg.operator_hmac_env, "")
        self.transport = transport or (lambda req, timeout: urllib.request.urlopen(req, timeout=timeout))
        self.failures: list[str] = []

    def enabled(self) -> bool:
        return bool(self.endpoint and self.hmac_key)

    def notify(self, reason: str, payload: dict[str, Any]) -> bool:
        """Fire-and-forget alert with one retry. Failures are logged, never raised."""
        body = json.dumps({"reason": reason, "payload": payload, "ts": time.time()},
                          sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        if not self.endpoint:
            self.failures.append("operator endpoint not configured")
            return False
        sig = hmac.new(self.hmac_key.encode("utf-8"), body, hashlib.sha256).hexdigest() if self.hmac_key else ""
        for attempt in range(2):
            try:
                req = urllib.request.Request(
                    self.endpoint, data=body, method="POST",
                    headers={
                        "Content-Type": "application/json",
                        "X-Signature": sig,
                        "X-Timestamp": str(int(time.time())),
                        "User-Agent": "TA-1-v4-operator-alert/1.0",
                    },
                )
                self.transport(req, 5.0)
                return True
            except Exception as e:  # noqa: BLE001 - failure must not block trading
                self.failures.append(f"attempt {attempt + 1}: {type(e).__name__}: {e}")
                if attempt == 0:
                    time.sleep(0.2)
        return False
