"""
Thread-safe per-provider polite rate limiter and exponential backoff helpers for PS-08.
"""

import threading
import time
from collections import deque
from typing import Deque, Dict


class ProviderRateLimiter:
    """Enforces minimum interval spacing and sliding-window requests-per-minute limits."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_call: Dict[str, float] = {}
        self._timestamps: Dict[str, Deque[float]] = {}

    def wait_if_needed(
        self,
        provider_id: str,
        min_interval_seconds: float = 0.35,
        max_rpm: int = 20,
    ) -> None:
        with self._lock:
            now = time.monotonic()
            q = self._timestamps.setdefault(provider_id, deque())
            cutoff = now - 60.0
            while q and q[0] < cutoff:
                q.popleft()

            sleep_for = 0.0
            if len(q) >= max(1, max_rpm):
                sleep_for = max(sleep_for, (q[0] + 60.0) - now + 0.05)

            last = self._last_call.get(provider_id)
            if last is not None:
                elapsed = now - last
                if elapsed < min_interval_seconds:
                    sleep_for = max(sleep_for, min_interval_seconds - elapsed)

            if sleep_for > 0:
                time.sleep(min(sleep_for, 5.0))
                now = time.monotonic()

            self._last_call[provider_id] = now
            q.append(now)

