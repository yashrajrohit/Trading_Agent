"""
Bounded In-Memory TTL Cache Service for PS-12 (Phase 16).
Ensures heavy backtesting/research pipelines are never re-executed on dashboard page loads,
tracks cache age, and degrades cleanly on refresh failures.
"""

from collections import OrderedDict
from datetime import datetime, timezone
import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple


class DashboardCacheService:
    """Thread-safe LRU + TTL cache preserving freshness metadata."""

    def __init__(self, max_entries: int = 128):
        self.max_entries = max_entries
        self._lock = threading.Lock()
        self._store: OrderedDict[str, Dict[str, Any]] = OrderedDict()

    def get_or_compute(
        self,
        key: str,
        ttl_seconds: int,
        compute_fn: Callable[[], Any],
        force_refresh: bool = False,
    ) -> Tuple[Any, Dict[str, Any]]:
        now_m = time.monotonic()
        now_utc = datetime.now(timezone.utc).isoformat()
        with self._lock:
            entry = self._store.get(key)
            if not force_refresh and entry is not None:
                age = now_m - entry["monotonic"]
                if age <= ttl_seconds:
                    self._store.move_to_end(key)
                    entry["hits"] += 1
                    return entry["value"], {
                        "cache_key": key,
                        "cache_hit": True,
                        "stale_fallback": False,
                        "age_seconds": round(age, 2),
                        "ttl_seconds": ttl_seconds,
                        "cached_at_utc": entry["cached_at_utc"],
                    }

        # Execute compute outside lock so concurrent endpoints remain non-blocking
        try:
            val = compute_fn()
            with self._lock:
                self._store[key] = {
                    "value": val,
                    "monotonic": time.monotonic(),
                    "cached_at_utc": now_utc,
                    "hits": 1,
                }
                self._store.move_to_end(key)
                while len(self._store) > self.max_entries:
                    self._store.popitem(last=False)
            return val, {
                "cache_key": key,
                "cache_hit": False,
                "stale_fallback": False,
                "age_seconds": 0.0,
                "ttl_seconds": ttl_seconds,
                "cached_at_utc": now_utc,
            }
        except Exception:
            with self._lock:
                stale = self._store.get(key)
                if stale is not None:
                    return stale["value"], {
                        "cache_key": key,
                        "cache_hit": True,
                        "stale_fallback": True,
                        "age_seconds": round(time.monotonic() - stale["monotonic"], 2),
                        "ttl_seconds": ttl_seconds,
                        "cached_at_utc": stale["cached_at_utc"],
                    }
            raise

    def invalidate(self, prefix: Optional[str] = None) -> int:
        with self._lock:
            if not prefix:
                cnt = len(self._store)
                self._store.clear()
                return cnt
            keys = [k for k in self._store.keys() if k.startswith(prefix)]
            for k in keys:
                del self._store[k]
            return len(keys)

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "entries": len(self._store),
                "max_entries": self.max_entries,
                "keys": list(self._store.keys()),
            }

