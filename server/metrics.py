import time
from collections import deque


class Metrics:
    def __init__(self):
        self.started_at = time.time()
        self.messages_total = 0
        self.duplicates_total = 0
        self.errors_total = 0
        self.connections_total = 0
        self._timestamps = deque()            # when each message arrived
        self._latencies = deque(maxlen=200)   # last 200 processing times (ms)

    def record_connection(self) -> None:
        self.connections_total += 1

    def record_message(self, processing_ms: float) -> None:
        self.messages_total += 1
        self._timestamps.append(time.time())
        self._latencies.append(processing_ms)

    def record_duplicate(self) -> None:
        self.duplicates_total += 1

    def record_error(self) -> None:
        self.errors_total += 1

    def messages_per_second(self, window: float = 10.0) -> float:
        now = time.time()
        while self._timestamps and now - self._timestamps[0] > window:
            self._timestamps.popleft()
        return round(len(self._timestamps) / window, 2)

    def avg_processing_ms(self) -> float:
        if not self._latencies:
            return 0.0
        return round(sum(self._latencies) / len(self._latencies), 3)

    def snapshot(self, active_connections: int) -> dict:
        return {
            "active_connections": active_connections,
            "connections_total": self.connections_total,
            "messages_total": self.messages_total,
            "messages_per_second": self.messages_per_second(),
            "avg_processing_ms": self.avg_processing_ms(),
            "duplicates_blocked": self.duplicates_total,
            "errors_total": self.errors_total,
            "uptime_seconds": int(time.time() - self.started_at),
        }


metrics = Metrics()