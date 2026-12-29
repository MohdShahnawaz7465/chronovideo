"""ChronoVideo — Thread-safe bounded TTL/LRU cache."""

import threading
import time
from collections import OrderedDict
from typing import Any, Generic, Optional, TypeVar

T = TypeVar("T")


class TTLCache(Generic[T]):
    """In-memory thread-safe LRU cache with per-entry TTL expiration."""

    def __init__(self, max_size: int = 100, ttl_seconds: int = 3600):
        self.max_size = max(1, max_size)
        self.ttl_seconds = max(1, ttl_seconds)
        self._lock = threading.RLock()
        self._data: OrderedDict[str, tuple[float, T]] = OrderedDict()

    def _evict_expired(self, now: float) -> None:
        expired_keys = [k for k, (expires_at, _) in self._data.items() if expires_at <= now]
        for k in expired_keys:
            self._data.pop(k, None)

    def get(self, key: str, default: Optional[T] = None) -> Optional[T]:
        with self._lock:
            now = time.monotonic()
            item = self._data.get(key)
            if item is None:
                return default
            expires_at, value = item
            if expires_at <= now:
                self._data.pop(key, None)
                return default
            self._data.move_to_end(key)
            return value

    def set(self, key: str, value: T) -> None:
        with self._lock:
            now = time.monotonic()
            self._evict_expired(now)
            if key in self._data:
                self._data.move_to_end(key)
            self._data[key] = (now + self.ttl_seconds, value)
            while len(self._data) > self.max_size:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        return self.get(key) is not None

    def __getitem__(self, key: str) -> T:
        val = self.get(key)
        if val is None:
            raise KeyError(key)
        return val

    def __setitem__(self, key: str, value: T) -> None:
        self.set(key, value)

    def __len__(self) -> int:
        with self._lock:
            self._evict_expired(time.monotonic())
            return len(self._data)


class SlidingWindowRateLimiter:
    """Simple per-client-IP sliding-window rate limiter."""

    def __init__(self, limit_per_minute: int = 60, window_seconds: int = 60):
        self.limit = limit_per_minute
        self.window = window_seconds
        self._lock = threading.RLock()
        self._hits: dict[str, list[float]] = {}

    def allow(self, client_key: str) -> tuple[bool, int]:
        """Returns (allowed, retry_after_seconds)."""
        if self.limit <= 0:
            return True, 0
        with self._lock:
            now = time.monotonic()
            cutoff = now - self.window
            timestamps = [t for t in self._hits.get(client_key, []) if t > cutoff]
            if len(timestamps) >= self.limit:
                retry_after = max(1, int(self.window - (now - timestamps[0])) + 1)
                self._hits[client_key] = timestamps
                return False, retry_after
            timestamps.append(now)
            self._hits[client_key] = timestamps
            # Periodically prune stale client keys so dict cannot grow unbounded
            if len(self._hits) > 2000:
                stale = [k for k, ts in self._hits.items() if not ts or ts[-1] <= cutoff]
                for k in stale:
                    self._hits.pop(k, None)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


def ensure_safe_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}
