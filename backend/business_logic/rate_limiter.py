from abc import ABC, abstractmethod
from collections import deque
import threading
import time

from business_logic.exceptions import RateLimitError


class IRateLimiter(ABC):
    """Abstraksi rate limiter agar implementasi memori dapat ditukar Redis."""

    @abstractmethod
    def check_and_record(self, key: str, limit: int, window_seconds: int) -> None:
        """Catat permintaan untuk `key` atau lempar RateLimitError jika melewati batas."""


class SlidingWindowRateLimiter(IRateLimiter):
    """In-memory sliding window rate limiter (thread-safe dengan cleanup otomatis)."""

    def __init__(self, time_fn=time.monotonic, cleanup_interval: int = 500, max_keys: int = 2000):
        self._time_fn = time_fn
        self._cleanup_interval = max(1, cleanup_interval)
        self._max_keys = max(1, max_keys)
        self._buckets: dict[str, tuple[deque[float], int]] = {}
        self._ops = 0
        self._lock = threading.Lock()

    def _prune_expired(self, now: float) -> None:
        stale_keys = []
        for k, (dq, window_s) in self._buckets.items():
            cutoff = now - window_s
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if not dq:
                stale_keys.append(k)
        for k in stale_keys:
            del self._buckets[k]

    def check_and_record(self, key: str, limit: int, window_seconds: int) -> None:
        now = self._time_fn()
        cutoff = now - window_seconds
        with self._lock:
            self._ops += 1
            if self._ops >= self._cleanup_interval or len(self._buckets) > self._max_keys:
                self._ops = 0
                self._prune_expired(now)

            entry = self._buckets.get(key)
            if entry is None:
                bucket: deque[float] = deque()
                self._buckets[key] = (bucket, window_seconds)
            else:
                bucket, prev_window = entry
                if window_seconds > prev_window:
                    self._buckets[key] = (bucket, window_seconds)
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                raise RateLimitError(
                    "Terlalu banyak percobaan. Silakan coba lagi beberapa saat lagi"
                )
            bucket.append(now)


class NullRateLimiter(IRateLimiter):
    """No-op rate limiter untuk lingkungan test massal yang tidak menguji rate limit."""

    def check_and_record(self, key: str, limit: int, window_seconds: int) -> None:
        return None
