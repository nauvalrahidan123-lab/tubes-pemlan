from collections import OrderedDict
import threading
import time
from typing import Any


class TTLCache:
    """Thread-safe bounded in-memory TTL cache for hot read endpoints."""

    def __init__(self, max_entries: int = 512, enabled: bool = True):
        self.max_entries = max(1, max_entries)
        self.enabled = enabled
        self._lock = threading.Lock()
        self._store: OrderedDict[tuple[Any, ...], tuple[float, Any]] = OrderedDict()

    def get(self, key: tuple[Any, ...]) -> tuple[bool, Any]:
        if not self.enabled:
            return False, None
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return False, None
            expires_at, value = entry
            if expires_at <= now:
                self._store.pop(key, None)
                return False, None
            self._store.move_to_end(key)
            return True, value

    def set(self, key: tuple[Any, ...], value: Any, ttl_seconds: float) -> None:
        if not self.enabled or ttl_seconds <= 0:
            return
        expires_at = time.monotonic() + ttl_seconds
        with self._lock:
            if key in self._store:
                self._store.move_to_end(key)
            self._store[key] = (expires_at, value)
            while len(self._store) > self.max_entries:
                self._store.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()
