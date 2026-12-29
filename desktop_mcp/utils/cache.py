"""Fast thread-safe TTL cache for screen, window, and UI Automation metadata."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, TypeVar

T = TypeVar("T")


@dataclass(slots=True)
class _CacheEntry:
    value: Any
    expires_at: float


class TTLCache:
    """Lightweight monotonic-clock TTL cache with prefix invalidation."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._store: dict[str, _CacheEntry] = {}
        self.hits: int = 0
        self.misses: int = 0

    def get(self, key: str) -> Any | None:
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                self.misses += 1
                return None
            if entry.expires_at <= now:
                del self._store[key]
                self.misses += 1
                return None
            self.hits += 1
            return entry.value

    def set(self, key: str, value: Any, ttl_sec: float) -> Any:
        if ttl_sec <= 0:
            return value
        expires_at = time.monotonic() + ttl_sec
        with self._lock:
            self._store[key] = _CacheEntry(value=value, expires_at=expires_at)
        return value

    def get_or_set(self, key: str, ttl_sec: float, factory: Callable[[], T]) -> T:
        cached = self.get(key)
        if cached is not None:
            return cached
        value = factory()
        self.set(key, value, ttl_sec)
        return value

    def invalidate(self, key: str) -> None:
        with self._lock:
            self._store.pop(key, None)

    def invalidate_prefix(self, prefix: str) -> int:
        with self._lock:
            keys = [k for k in self._store if k.startswith(prefix)]
            for k in keys:
                del self._store[k]
            return len(keys)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "entries": len(self._store),
                "hits": self.hits,
                "misses": self.misses,
            }


_global_cache = TTLCache()


def get_cache() -> TTLCache:
    """Return shared global metadata cache."""
    return _global_cache
