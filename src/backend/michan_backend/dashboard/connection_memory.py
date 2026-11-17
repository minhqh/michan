"""Process-local connection evidence. A new instance starts UNKNOWN after restart."""

from datetime import datetime
from threading import RLock

from .ports import ConnectionSnapshot, ConnectionStatus


class InMemoryConnectionObservations:
    """Thread-safe injected connection observations for internal/mock adapters."""
    def __init__(self) -> None:
        """Start with no liveness evidence and a lock protecting adapter observations."""
        self._lock = RLock()
        self._values: dict[str, ConnectionSnapshot] = {}

    def snapshot(self, gateway_id: str) -> ConnectionSnapshot:
        """Return recorded evidence or UNKNOWN when this process has no observation."""
        with self._lock:
            return self._values.get(gateway_id, ("UNKNOWN", None))

    def record(
        self,
        gateway_id: str,
        status: ConnectionStatus,
        observed_at: datetime
    ) -> None:
        """Retain only newer observations; the calling service validates their contents."""
        with self._lock:
            previous = self._values.get(gateway_id)
            if previous is None or observed_at > previous[1]:
                self._values[gateway_id] = (status, observed_at)
