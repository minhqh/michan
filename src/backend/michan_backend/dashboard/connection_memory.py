"""Process-local connection evidence. A new instance starts UNKNOWN after restart."""

from threading import RLock

from .ports import ConnectionSnapshot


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
