"""Client-side order token bucket and API retry/backoff helpers (v4.1 gap closure)."""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Optional


@dataclass
class TokenBucket:
    """Simple monotonic token bucket for outbound ORDER submissions.

    `acquire()` waits until a token is available. This is client-side pacing
    only; the venue's own limits still govern and a 429 on order POST is treated
    as ambiguous/UNKNOWN by the adapter, never blindly retried.
    """

    rate_per_sec: float
    burst: float
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep

    def __post_init__(self) -> None:
        self.rate_per_sec = float(self.rate_per_sec)
        self.burst = float(self.burst)
        if self.rate_per_sec <= 0 or self.burst < 1:
            raise ValueError("TokenBucket requires positive rate and burst >= 1")
        self._tokens = float(self.burst)
        self._last = float(self.clock())

    def _refill(self) -> None:
        now = float(self.clock())
        elapsed = max(0.0, now - self._last)
        self._tokens = min(self.burst, self._tokens + elapsed * self.rate_per_sec)
        self._last = now

    def acquire(self, tokens: float = 1.0) -> float:
        """Return total seconds slept waiting for tokens."""
        if tokens <= 0 or tokens > self.burst:
            raise ValueError("token request must be in (0, burst]")
        waited = 0.0
        while True:
            self._refill()
            if self._tokens >= tokens - 1e-12:
                self._tokens -= tokens
                return waited
            need = tokens - self._tokens
            delay = need / self.rate_per_sec
            self.sleep(delay)
            waited += delay
            self._last = float(self.clock())  # advance after sleep for deterministic fake clocks
            self._tokens = min(self.burst, self._tokens + delay * self.rate_per_sec)


def compute_backoff(attempt: int, base_sec: float, max_sec: float,
                    retry_after: Optional[float] = None) -> float:
    """Exponential backoff, honoring a numeric Retry-After floor."""
    delay = min(max_sec, base_sec * (2 ** max(0, attempt)))
    if retry_after is not None:
        try:
            delay = max(delay, min(max_sec, float(retry_after)))
        except (TypeError, ValueError):
            pass
    return max(0.0, delay)


def parse_retry_after(value) -> Optional[float]:
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return None
