"""Trusted process-local connection evidence, independent of telemetry/receipts."""

from datetime import datetime
from typing import Literal, NotRequired, Protocol, TypedDict


class TelemetryEvent(TypedDict):
    """Closed v1 telemetry payload handed to trusted internal ingestion."""
    schema_version: Literal[1]
    gateway_id: str
    event_id: str
    sensor_id: str
    measured_at: str
    is_replay: bool
    measurements: dict[str, object]


class ConfirmedObservation(TypedDict):
    """Ordered device-state evidence with optional source-time provenance."""
    device_id: str
    state: Literal["OPEN", "CLOSED", "ON", "OFF"]
    observed_at: datetime
    last_command_id: str | None
    manual_override_until: datetime | None
    source_revision: int
    source_kind: Literal["DRAFT_MOCK", "FUTURE_VERIFIED", "COMMAND_ACK"]
    observed_time_source: NotRequired[Literal["SOURCE_APPLIED", "BACKEND_RECEIVED", "LEGACY"]]


class ConnectionObservationUnavailable(Exception):
    """The trusted adapter has no usable current-epoch evidence."""


ConnectionStatus = Literal["ONLINE", "OFFLINE", "UNKNOWN"]
ConnectionSnapshot = tuple[ConnectionStatus, datetime | None]


class ConnectionObservationPort(Protocol):
    """Evidence for this process epoch supplied by a trusted internal adapter."""

    def snapshot(self, gateway_id: str) -> ConnectionSnapshot:
        """Return current-process trusted liveness evidence for one Gateway."""
        ...

    def record(
        self,
        gateway_id: str,
        status: ConnectionStatus,
        observed_at: datetime
    ) -> None:
        """Record an adapter observation; telemetry alone cannot establish liveness."""
        ...
