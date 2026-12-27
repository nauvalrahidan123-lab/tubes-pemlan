import os
import threading
import time
from collections import deque
from dataclasses import dataclass, field


def default_strict_guards() -> bool:
    return os.getenv("BATTLEHUB_STRICT_GUARDS", "true").lower() not in ("0", "false", "no")


def normalize_text(text: str) -> str:
    return " ".join((text or "").strip().lower().split())


@dataclass(frozen=True)
class AntiAbusePolicy:
    strict_guards: bool = field(default_factory=default_strict_guards)
    max_teams_per_game: int = 1
    max_teams_total: int = 5
    max_pending_join_requests: int = 3
    max_active_tournaments_per_user: int = 3
    duplicate_window_seconds: int = 120
    auto_hide_unique_reports: int = 3
    chat_strike_threshold: int = 3
    chat_strike_window_seconds: int = 120
    chat_auto_mute_seconds: int = 180
    late_cancel_window_hours: int = 24
    penalty_threshold: int = 2
    penalty_cooldown_hours: int = 48


class ChatSpamStrikeTracker:
    """Pencatat strike spam chat per (room_id, user_id) di memori (thread-safe)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._events: dict[tuple[int, int], deque[float]] = {}

    def record_strike(self, room_id: int, user_id: int, window_seconds: int) -> int:
        now = time.monotonic()
        cutoff = now - window_seconds
        key = (room_id, user_id)
        with self._lock:
            dq = self._events.setdefault(key, deque())
            while dq and dq[0] <= cutoff:
                dq.popleft()
            dq.append(now)
            return len(dq)

    def clear(self, room_id: int, user_id: int) -> None:
        with self._lock:
            self._events.pop((room_id, user_id), None)
