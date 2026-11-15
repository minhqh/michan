"""Trusted process-local connection evidence, independent of telemetry/receipts."""

from datetime import datetime
from typing import Literal, Protocol


class ConnectionObservationUnavailable(Exception):
    """The trusted adapter has no usable current-epoch evidence."""


ConnectionStatus = Literal["ONLINE", "OFFLINE", "UNKNOWN"]
ConnectionSnapshot = tuple[ConnectionStatus, datetime | None]


class ConnectionObservationPort(Protocol):
    """Evidence for this process epoch supplied by a trusted internal adapter."""

    def snapshot(self, gateway_id: str) -> ConnectionSnapshot:
        """Return current-process trusted liveness evidence for one Gateway."""
        ...
