import threading
from collections import Counter, OrderedDict, defaultdict, deque

from audit_log.interfaces import ILogTracker
from audit_log.log_entry import LogEntry


class MemoryLogTracker(ILogTracker):
    def __init__(
        self,
        max_history: int = 5000,
        max_endpoints_per_status: int = 1000,
        max_unique_ips: int = 10000,
    ):
        self._lock = threading.Lock()
        self._max_unique_ips = max(1, max_unique_ips)
        self._total_requests = 0
        self._status_counter: Counter = Counter()
        self._endpoints_by_status: dict[int, deque[str]] = defaultdict(
            lambda: deque(maxlen=max_endpoints_per_status)
        )
        self._unique_ips: OrderedDict[str, None] = OrderedDict()
        self._history: deque[LogEntry] = deque(maxlen=max_history)

    def record_log(self, entry: LogEntry) -> None:
        if not isinstance(entry.status_code, int):
            raise ValueError("status_code harus integer")
        with self._lock:
            self._total_requests += 1
            self._status_counter[entry.status_code] += 1
            self._endpoints_by_status[entry.status_code].append(entry.endpoint)
            if entry.ip_address in self._unique_ips:
                self._unique_ips.move_to_end(entry.ip_address)
            else:
                self._unique_ips[entry.ip_address] = None
                while len(self._unique_ips) > self._max_unique_ips:
                    self._unique_ips.popitem(last=False)
            self._history.append(entry)

    def get_frequency_by_status(self) -> Counter:
        with self._lock:
            return Counter(self._status_counter)

    def get_total_requests(self) -> int:
        with self._lock:
            return self._total_requests

    def get_endpoints_by_status(self) -> dict:
        with self._lock:
            return {k: list(v) for k, v in self._endpoints_by_status.items()}

    def get_unique_ip_count(self) -> int:
        with self._lock:
            return len(self._unique_ips)

    def get_history(self) -> list:
        with self._lock:
            return list(self._history)
