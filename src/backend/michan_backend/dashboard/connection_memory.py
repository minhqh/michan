"""Process-local connection evidence. A new instance starts UNKNOWN after restart."""

from datetime import datetime
from threading import RLock

from .ports import ConnectionSnapshot, ConnectionStatus


class InMemoryConnectionObservations:
    def __init__(self) -> None:
        self._lock = RLock()
        self._values: dict[str, ConnectionSnapshot] = {}

    def snapshot(self, gateway_id: str) -> ConnectionSnapshot:
        with self._lock:
            return self._values.get(gateway_id, ("UNKNOWN", None))

    def record(
        self, gateway_id: str, status: ConnectionStatus, observed_at: datetime
    ) -> None:
        with self._lock:
            previous = self._values.get(gateway_id)
            if previous is None or observed_at > previous[1]:
                self._values[gateway_id] = (status, observed_at)
